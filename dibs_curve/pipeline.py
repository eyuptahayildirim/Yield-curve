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
    quality: dict = field(default_factory=dict)  # date -> {ok, neden, rmse, ayıklanan, en_kötü}
    basis: dict = field(default_factory=dict)  # date -> {ölçüldü, taşınan_bp} kısa uç bazı (TLREF'e göre)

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


def fit_quality(snap: Snapshot, fit: FitResult, cfg: Config, check_rmse: bool = True) -> tuple:
    """Uyum kalitesi kapısı: (iyi mi, neden). Kötü gün spread istatistiklerine ve Kalman'a girmez.
    Kontroller: eğri sayısal mı, sıfır faizler makul aralıkta mı, piyasa getirilerinden aşırı sapıyor mu,
    (fiyatlama eğrisinde) RMSE eşiği. Adil değer eğrisi bilerek pürüzsüz olduğundan RMSE'ye bakılmaz."""
    used = fit.used & snap.has_quote
    if used.sum() < 4:
        return False, "çok az seri"
    ttm = np.array([(b.maturity - snap.settle).days / 365.0 for b in snap.bonds])
    T = np.linspace(0.05, max(float(ttm[used].max()), 0.2), 40)
    z = fit.curve.zero_annual(T)
    if not np.all(np.isfinite(z)):
        return False, "eğri sayısal değil"
    if z.min() < cfg.yield_floor - 1e-9 or z.max() > cfg.yield_cap:
        return False, f"sıfır faiz %{100 * z.min():.0f}–%{100 * z.max():.0f}, makul aralık dışında"
    ym = float(np.nanmedian(snap.y_mid[used]))
    dev = float(np.max(np.abs(z - ym)) * 1e4)
    if dev > cfg.fit_max_dev_bp:
        return False, f"eğri piyasa getirilerinin medyanından {dev:.0f} bp sapıyor"
    if check_rmse and fit.rmse_bp > cfg.fit_max_rmse_bp:
        return False, f"RMSE {fit.rmse_bp:.0f} bp"
    return True, ""


def _quality_row(snap: Snapshot, pc: FitResult, ok: bool, why: str) -> dict:
    err = np.where(np.isfinite(pc.err_bp), pc.err_bp, 0.0)
    worst = np.argsort(-np.abs(err))[:3]
    scr = np.where(snap.screened)[0] if snap.screened is not None else []
    yq = np.where(snap.yield_quoted)[0] if snap.yield_quoted is not None else []
    return {"ok": ok, "neden": why, "rmse_bp": pc.rmse_bp, "kullanılan": int((pc.used & snap.has_quote).sum()),
            "ayıklanan": ", ".join(f"{snap.bonds[i].isin} (%{100 * snap.screened_y[i]:.1f})" for i in scr),
            "faizden_çevrilen": ", ".join(f"{snap.bonds[i].isin} ({snap.raw_last[i]:.2f} → {snap.clean_mid[i]:.2f})"
                                          for i in yq if np.isfinite(snap.clean_mid[i])),
            "en_kötü": ", ".join(f"{snap.bonds[i].isin} ({pc.err_bp[i]:+.0f} bp)" for i in worst
                                 if np.isfinite(pc.err_bp[i]))}


def first_segment_identified(snap: Snapshot, cfg: Config) -> bool:
    """İlk segmentte (valör -> ilk PPK etkin günü) vadesi dolan kotasyonlu seri var mı? Varsa kısa uç bazı
    veriden ölçülür; yoksa segmenti veri belirlemez (çıpa = TLREF + son ölçülen baz)."""
    from .curves import PricingCurveFitter

    bounds, _ = PricingCurveFitter(cfg).layout(snap)
    if len(bounds) < 2:
        return False
    s1 = bounds[1] + 3.0 / 365.0
    mat = np.array([t[-1] for t, _ in snap.block.per_bond])
    ok = snap.has_quote & ~snap.event_excl & (mat <= s1)
    return bool(ok.any())


def fair_value_fitter(cfg: Config):
    if cfg.fair_value_model == "svensson":
        return SvenssonFitter(cfg)
    cfg_fv = replace(cfg, knot_tenors=cfg.fv_knot_tenors, lam_curv=cfg.fv_lam_curv, benchmark_mult=1.0)
    return PricingCurveFitter(cfg_fv)


def run_history(static: pd.DataFrame, quotes: pd.DataFrame, anchor: pd.DataFrame | None, cfg: Config,
                start=None, end=None, verbose: bool = True, events: pd.DataFrame | None = None,
                asof_settle=None) -> History:
    """asof_settle: son günün (bugünkü fotoğraf) valörü. Hafta sonu çalıştırmada fiyat günü cuma, valör pazartesi."""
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
    prev_prem_pc = prev_prem_fv = 0.0
    prem_seen_pc = prem_seen_fv = False
    basis_est = None  # son ölçülen kısa uç bazı (sürekli faiz, ondalık)
    alpha = float(getattr(cfg, "basis_ewma_alpha", 0.5))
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
                              auction_yields=cal.auction_yields(d),
                              settle=asof_settle if (asof_settle is not None and k == len(dates) - 1) else None)
        if (snap.has_quote & ~snap.event_excl).sum() < 6:
            continue
        ident = False
        if snap.anchor_cont is not None:
            ident = first_segment_identified(snap, cfg)
            snap.basis_identified = ident
            if basis_est is not None:
                snap.anchor_fit = snap.anchor_cont + basis_est
            snap.lam_anchor_fit = cfg.lam_anchor if (ident or basis_est is None) else cfg.lam_anchor_carry
        ex = snap.event_excl
        # prim önseli: yalnız önceki iyi günde prim gerçekten tahmin edilebildiyse (yoksa serbest tahmin)
        prior_pc = prev_prem_pc if prem_seen_pc else None
        prior_fv = prev_prem_fv if prem_seen_fv else None
        pc = pcf.fit(snap, init=prev_pc, exclude=ex, init_prem=prev_prem_pc, prior_prem=prior_pc)
        fv = fvf.fit(snap, init=prev_fv, exclude=ex, init_prem=prev_prem_fv, prior_prem=prior_fv) \
            if hasattr(fvf, "prices_with_premium") else fvf.fit(snap, init=prev_fv, exclude=ex)
        snap.prior_prem = prior_pc  # bir-dışarıda testi aynı önseli kullanır
        sv = svf.fit(snap, init=prev_sv, exclude=ex)
        ok_pc, why_pc = fit_quality(snap, pc, cfg)
        ok_fv, why_fv = fit_quality(snap, fv, cfg, check_rmse=False)
        fit_ok = ok_pc and ok_fv
        why = "; ".join(x for x in (why_pc and f"fiyatlama: {why_pc}", why_fv and f"adil değer: {why_fv}") if x)
        hist.quality[d] = _quality_row(snap, pc, fit_ok, why)
        if fit_ok:  # kötü günün parametreleri ertesi güne başlangıç olmasın
            prev_pc, prev_fv = pc.params, fv.params
            prev_prem_pc, prev_prem_fv = pc.zero_prem, getattr(fv, "zero_prem", 0.0)
            prem_seen_pc = prem_seen_pc or pc.prem_used
            prem_seen_fv = prem_seen_fv or getattr(fv, "prem_used", False)
            if ident and snap.anchor_cont is not None:
                meas = float(pc.curve.fs[0]) - snap.anchor_cont
                basis_est = meas if basis_est is None else alpha * meas + (1 - alpha) * basis_est
        if snap.anchor_cont is not None:
            hist.basis[d] = {"ölçüldü": bool(ident and fit_ok),
                             "taşınan_bp": None if basis_est is None else basis_est * 1e4}
        prev_sv = sv.params
        hist.snaps[d], hist.pc[d], hist.fv[d], hist.sv[d] = snap, pc, fv, sv
        kd = None
        if kfc is not None and fit_ok:  # kötü günde Kalman güncellenmez (durum sonraki iyi güne taşınır)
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
                         bool(snap.good[i]) and fit_ok, bool(snap.has_quote[i]), bool(snap.benchmark[i]),
                         bool(pc.used[i]), snap.dmod[i], snap.dirty_mid[i], snap.clean_mid[i],
                         (b.maturity - snap.settle).days / 365.0, bool(snap.event_excl[i]),
                         bool(snap.auction_obs[i]), snap.free_float[i],
                         k_curve[i], k_fair[i], k_sdc[i], k_sdf[i], k_spr[i], k_inn[i], k_inns[i], k_loo[i], k_loos[i],
                         k_perm[i], k_dev[i], k_devs[i], fit_ok))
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
                                            "kf_perm_bp", "kf_dev_bp", "kf_dev_sd_bp", "fit_ok"])
    if verbose and hist.quality:
        bad = [d for d, qq in hist.quality.items() if not qq["ok"]]
        n_scr = sum(1 for qq in hist.quality.values() if qq["ayıklanan"])
        print(f"  Uyum kalitesi: {len(hist.quality)} gün, {len(bad)} kötü gün (spread istatistiklerine girmedi), "
              f"{n_scr} günde kaba veri hatası ayıklandı — ayrıntı: Geçmiş_Kalite sayfası")
    return hist
