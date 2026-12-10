"""Günlük eğri tahminlerini geçmiş boyunca çalıştırır ve panelleri saklar."""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from .config import Config
from .curves import FitResult, PricingCurveFitter, SvenssonFitter
from .data import Snapshot, build_snapshot, make_bonds
from .events import EventCalendar
from .kalman import KalmanCurve


@dataclass
class History:
    cfg: Config
    dates: list
    snaps: dict = field(default_factory=dict)  # date -> Snapshot
    pc: dict = field(default_factory=dict)  # date -> FitResult (fiyatlama eğrisi)
    fv: dict = field(default_factory=dict)  # date -> FitResult (adil değer eğrisi — sinyal)
    sv: dict = field(default_factory=dict)  # date -> FitResult (Svensson — karşılaştırma)
    kf: dict = field(default_factory=dict)  # date -> KFDay (Kalman bulutu)
    long: pd.DataFrame | None = None  # date, isin, ... uzun format
    names: dict = field(default_factory=dict)
    events: EventCalendar | None = None
    amt_out_mn: dict = field(default_factory=dict)
    kalman: KalmanCurve | None = None

    def panel(self, col: str) -> pd.DataFrame:
        return self.long.pivot(index="date", columns="isin", values=col).sort_index()

    @property
    def asof(self):
        return self.dates[-1]


def _bench_from_vol(vol_row: pd.Series, bonds, asof, cfg: Config) -> set:
    if cfg.benchmark_isins:
        return set(cfg.benchmark_isins)
    out = set()
    edges = cfg.benchmark_buckets
    for lo, hi in zip(edges[:-1], edges[1:]):
        best, best_v = None, 0.0
        for b in bonds:
            if b.kind not in cfg.curve_kinds:
                continue
            m = (b.maturity - asof).days / 365.0
            v = vol_row.get(b.isin, np.nan)
            if lo <= m < hi and np.isfinite(v) and v > best_v:
                best, best_v = b.isin, v
        if best:
            out.add(best)
    return out


def fair_value_fitter(cfg: Config):
    if cfg.fair_value_model == "svensson":
        return SvenssonFitter(cfg)
    cfg_fv = replace(cfg, knot_tenors=cfg.fv_knot_tenors, lam_curv=cfg.fv_lam_curv, benchmark_mult=1.0)
    return PricingCurveFitter(cfg_fv)


def run_history(static: pd.DataFrame, quotes: pd.DataFrame, anchor: pd.DataFrame | None, cfg: Config,
                start=None, end=None, verbose: bool = True, events: pd.DataFrame | None = None) -> History:
    bonds_all = make_bonds(static, cfg)
    names = {b.isin: b.name for b in bonds_all}
    cal = EventCalendar(cfg, events)
    amt_out_mn = {b.isin: (b.amt_out / 1e6 if b.amt_out is not None and np.isfinite(b.amt_out) else np.nan)
                  for b in bonds_all}
    q = quotes.copy()
    if start is not None:
        q_dates = q.loc[q["date"] >= pd.Timestamp(start), "date"]
    else:
        q_dates = q["date"]
    # pd.Timestamp'e çevir: eski pandas (1.x) unique() sonucunu numpy.datetime64 olarak döndürür
    dates = sorted(pd.Timestamp(d) for d in q_dates.unique() if end is None or pd.Timestamp(d) <= pd.Timestamp(end))
    by_date = {pd.Timestamp(d): g for d, g in q.groupby("date")}

    vol = q.pivot_table(index="date", columns="isin", values="volume", aggfunc="last").sort_index()
    vol_roll = vol.fillna(0).rolling(cfg.benchmark_lookback_days, min_periods=1).mean()

    anc = None
    if anchor is not None and len(anchor):
        anc = anchor.set_index("date")["rate"].sort_index()

    pcf, fvf, svf = PricingCurveFitter(cfg), fair_value_fitter(cfg), SvenssonFitter(cfg)
    hist = History(cfg=cfg, dates=list(dates), names=names, events=cal, amt_out_mn=amt_out_mn)
    kfc = KalmanCurve(cfg) if cfg.use_kalman else None
    hist.kalman = kfc
    kf_state = None
    rows = []
    prev_pc = prev_fv = prev_sv = None
    t0 = time.time()
    for k, d in enumerate(dates):
        bench = _bench_from_vol(vol_roll.loc[d] if d in vol_roll.index else pd.Series(dtype=float),
                                bonds_all, d, cfg)
        a = None
        if anc is not None:
            s = anc.loc[:d]
            a = float(s.iloc[-1]) if len(s) else None
        snap = build_snapshot(bonds_all, by_date.get(d, q.iloc[0:0]), d, cfg, bench, a,
                              exclude=cal.exclude_from_curve(d), free_float=cal.free_float(d, amt_out_mn),
                              auction_yields=cal.auction_yields(d))
        if (snap.has_quote & ~snap.event_excl).sum() < 6:
            continue
        ex = snap.event_excl
        pc = pcf.fit(snap, init=prev_pc, exclude=ex)
        fv = fvf.fit(snap, init=prev_fv, exclude=ex)
        sv = svf.fit(snap, init=prev_sv, exclude=ex)
        prev_pc, prev_fv, prev_sv = pc.params, fv.params, sv.params
        hist.snaps[d], hist.pc[d], hist.fv[d], hist.sv[d] = snap, pc, fv, sv
        kd = None
        if kfc is not None:
            try:
                kd = kfc.step(kf_state, snap, pc, cal)
                kf_state = kd.state
                hist.kf[d] = kd
            except (np.linalg.LinAlgError, ValueError) as e:  # filtreyi yeniden başlat
                if verbose:
                    print(f"  Kalman yeniden başlatıldı ({pd.Timestamp(d).date()}): {e}")
                kf_state = None
        nan = np.full(len(snap.bonds), np.nan)
        k_curve = kd.y_curve if kd else nan
        k_fair = kd.y_fair if kd else nan
        k_sdc = kd.sd_curve_bp if kd else nan
        k_sdf = kd.sd_fair_bp if kd else nan
        k_spr = kd.spread_bp if kd else nan
        k_dev = kd.dev_bp if kd else nan
        k_devs = kd.dev_sd_bp if kd else nan
        k_perm = kd.perm_bp if kd else nan
        k_inn = kd.innov_bp if kd else nan
        k_inns = kd.innov_sd_bp if kd else nan
        k_loo = kd.loo_bp if kd else nan
        k_loos = kd.loo_sd_bp if kd else nan
        for i, b in enumerate(snap.bonds):
            rows.append((d, b.isin, snap.y_mid[i], pc.y_model[i], fv.y_model[i], sv.y_model[i], snap.ba_bp[i],
                         bool(snap.good[i]), bool(snap.has_quote[i]), bool(snap.benchmark[i]),
                         bool(pc.used[i]), snap.dmod[i], snap.dirty_mid[i], snap.clean_mid[i],
                         (b.maturity - snap.settle).days / 365.0, bool(snap.event_excl[i]),
                         bool(snap.auction_obs[i]), snap.free_float[i],
                         k_curve[i], k_fair[i], k_sdc[i], k_sdf[i], k_spr[i], k_inn[i], k_inns[i], k_loo[i], k_loos[i],
                         k_perm[i], k_dev[i], k_devs[i]))
        if verbose and (k % 25 == 0 or k == len(dates) - 1):
            print(f"  {pd.Timestamp(d).date()}  tahvil={snap.has_quote.sum():3d}  "
                  f"RMSE fiyatlama={pc.rmse_bp:5.1f}bp  adil değer={fv.rmse_bp:5.1f}bp  "
                  f"Svensson={sv.rmse_bp:5.1f}bp  "
                  f"({time.time() - t0:.0f}s)")
    hist.dates = [d for d in dates if d in hist.snaps]
    hist.long = pd.DataFrame(rows, columns=["date", "isin", "y_mkt", "y_pc", "y_fv", "y_sv", "ba_bp", "good",
                                            "has_quote", "benchmark", "used_pc", "dmod", "dirty", "clean", "ttm",
                                            "event_excl", "auction_obs", "free_float",
                                            "y_kf", "y_kf_fair", "kf_sd_curve_bp", "kf_sd_fair_bp", "kf_spread_bp",
                                            "kf_innov_bp", "kf_innov_sd_bp", "kf_loo_bp", "kf_loo_sd_bp",
                                            "kf_perm_bp", "kf_dev_bp", "kf_dev_sd_bp"])
    return hist
