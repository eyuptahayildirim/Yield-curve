"""Veri yükleme ve günlük piyasa fotoğrafı (snapshot) oluşturma."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .bonds import Bond, CFBlock, mod_duration, yield_from_price
from .config import Config


# ====================================================================== CSV yükleyiciler
def load_static_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["maturity", "issue_date"])
    for c in ("coupon", "freq", "amt_out"):
        if c not in df:
            df[c] = np.nan
    df["coupon"] = df["coupon"].fillna(0.0)
    df["freq"] = df["freq"].fillna(0).astype(int)
    df["kind"] = df["kind"].fillna("FIXED").str.upper()
    return df


def load_quotes_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"])
    for c in ("bid", "ask", "last", "volume"):
        if c not in df:
            df[c] = np.nan
    df["date"] = df["date"].dt.normalize()
    return df


def load_anchor_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"])
    df["date"] = df["date"].dt.normalize()
    return df


def make_bonds(static: pd.DataFrame, cfg: Config) -> list[Bond]:
    bonds = []
    inc = tuple(getattr(cfg, "include_isin_prefixes", ()) or ())
    ccys = tuple(getattr(cfg, "allowed_currencies", ()) or ())
    for r in static.itertuples(index=False):
        if any(str(r.isin).startswith(p) for p in cfg.exclude_isin_prefixes):
            continue
        if inc and not str(r.isin).startswith(inc):  # yalnızca DİBS (TRT/TRB)
            continue
        ccy = getattr(r, "currency", None)
        if ccys and isinstance(ccy, str) and ccy.strip() and ccy.strip().upper() not in ccys:
            continue
        bonds.append(Bond(isin=r.isin, name=str(getattr(r, "name", r.isin)), maturity=r.maturity,
                          coupon=float(r.coupon), freq=int(r.freq), kind=str(r.kind),
                          issue_date=getattr(r, "issue_date", None), amt_out=getattr(r, "amt_out", np.nan)))
    return bonds


def settle_date(date, lag_days: int) -> pd.Timestamp:
    d = pd.Timestamp(date).normalize()
    if lag_days <= 0:
        return d
    return pd.Timestamp(np.busday_offset(d.date(), lag_days, roll="forward"))


# ====================================================================== gösterge seçimi
def pick_benchmarks(quotes: pd.DataFrame, bonds: list[Bond], asof, cfg: Config) -> set[str]:
    """Her vade diliminde son N günün en yüksek ortalama hacimli serisi."""
    if cfg.benchmark_isins:
        return set(cfg.benchmark_isins)
    asof = pd.Timestamp(asof)
    dates = np.sort(quotes.loc[quotes["date"] <= asof, "date"].unique())[-cfg.benchmark_lookback_days:]
    q = quotes[quotes["date"].isin(dates)]
    vol = q.groupby("isin")["volume"].mean().fillna(0)
    out = set()
    edges = cfg.benchmark_buckets
    for lo, hi in zip(edges[:-1], edges[1:]):
        cands = [b for b in bonds if b.kind in cfg.curve_kinds
                 and lo <= (b.maturity - asof).days / 365 < hi and vol.get(b.isin, 0) > 0]
        if cands:
            out.add(max(cands, key=lambda b: vol.get(b.isin, 0)).isin)
    return out


# ====================================================================== snapshot
@dataclass
class Snapshot:
    date: pd.Timestamp
    settle: pd.Timestamp
    bonds: list
    block: CFBlock
    accrued: np.ndarray
    bid: np.ndarray
    ask: np.ndarray
    clean_mid: np.ndarray
    dirty_mid: np.ndarray
    y_mid: np.ndarray
    y_bid: np.ndarray
    y_ask: np.ndarray
    ba_bp: np.ndarray
    dmod: np.ndarray
    volume: np.ndarray
    has_quote: np.ndarray  # fiyat var (orta ya da son)
    good: np.ndarray  # alış+satış var ve makas makul
    benchmark: np.ndarray
    weight: np.ndarray  # likidite ağırlığı (gösterge çarpanı hariç)
    anchor_cont: float | None  # gecelik çıpa, sürekli bileşik
    event_excl: np.ndarray | None = None  # bugün olay nedeniyle eğriden çıkarılacak seriler
    free_float: np.ndarray | None = None  # serbest dolaşım oranı (0-1)
    auction_obs: np.ndarray | None = None  # fiyatı ihale sonucundan gelen seriler
    screened: np.ndarray | None = None  # kaba veri hatası diye ayıklanan baskılar
    screened_y: np.ndarray | None = None  # ayıklananların ham getirisi (rapor için)

    @property
    def isins(self) -> list[str]:
        return [b.isin for b in self.bonds]

    def index_of(self, isin: str) -> int:
        return self.isins.index(isin)


def build_snapshot(bonds_all: list[Bond], quotes_day: pd.DataFrame, date, cfg: Config,
                   benchmarks: set[str] | None = None, anchor_pct: float | None = None,
                   exclude: set | None = None, free_float: dict | None = None,
                   auction_yields: dict | None = None) -> Snapshot:
    date = pd.Timestamp(date).normalize()
    settle = settle_date(date, cfg.settle_lag_days)
    q = quotes_day.set_index("isin") if len(quotes_day) else pd.DataFrame(columns=["bid", "ask", "last", "volume"])
    benchmarks = benchmarks or set()

    bonds, cfs, acc = [], [], []
    for b in bonds_all:
        if b.kind not in cfg.curve_kinds:
            continue
        if (b.maturity - settle).days < cfg.min_days_to_maturity:
            continue
        t, a, ai = b.cashflows(settle)
        if len(t) == 0:
            continue
        bonds.append(b)
        cfs.append((t, a))
        acc.append(ai)
    n = len(bonds)
    block = CFBlock.from_lists(cfs)
    acc = np.array(acc)

    def col(name):
        out = np.full(n, np.nan)
        if name in q.columns:
            for i, b in enumerate(bonds):
                if b.isin in q.index:
                    v = q.at[b.isin, name]
                    if isinstance(v, pd.Series):
                        v = v.iloc[-1]
                    out[i] = v
        return out

    bid, ask, last, vol = col("bid"), col("ask"), col("last"), col("volume")
    two_sided = np.isfinite(bid) & np.isfinite(ask) & (ask >= bid)
    clean_mid = np.where(two_sided, (bid + ask) / 2, np.nan)
    if getattr(cfg, "price_field", "mid") == "last":  # seçilen kaynağın PX_LAST'ı (Excel kontrolüyle aynı fiyat)
        clean_mid = np.where(np.isfinite(last), last, clean_mid)
    if cfg.use_last_if_no_quote:
        clean_mid = np.where(np.isnan(clean_mid), last, clean_mid)
    dirty_mid = clean_mid + acc

    y_mid = np.full(n, np.nan)
    y_bid = np.full(n, np.nan)
    y_ask = np.full(n, np.nan)
    dmod = np.full(n, np.nan)
    for i, (t, a) in enumerate(cfs):
        if np.isfinite(dirty_mid[i]):
            y_mid[i] = yield_from_price(t, a, dirty_mid[i])
            dmod[i] = mod_duration(t, a, y_mid[i])
        if two_sided[i]:
            y_bid[i] = yield_from_price(t, a, bid[i] + acc[i], y_mid[i])
            y_ask[i] = yield_from_price(t, a, ask[i] + acc[i], y_mid[i])
    ba_bp = (y_bid - y_ask) * 1e4

    # kaba veri hatası ayıklama: makul aralık dışı getiri ya da vadece en yakın komşulardan aşırı sapma
    # (vadesine yaklaşan bayat fiyatlı bono, yanlış birimde fiyat...). Ayıklanan seri bugün "kotasyonsuz"
    # sayılır; model onu eğri + spread geçmişinden fiyatlar.
    screened = np.zeros(n, dtype=bool)
    screened_y = np.full(n, np.nan)
    ok = np.isfinite(y_mid)
    screened |= ok & ((y_mid < cfg.yield_floor) | (y_mid > cfg.yield_cap))
    ttm = np.array([(b.maturity - settle).days / 365.0 for b in bonds])
    cand = np.where(ok & ~screened)[0]
    k_nb = int(getattr(cfg, "screen_neighbors", 6))
    if len(cand) > k_nb:
        for i in cand:
            others = cand[cand != i]
            nb = others[np.argsort(np.abs(ttm[others] - ttm[i]))[:k_nb]]
            ref = np.median(y_mid[nb])
            if abs(y_mid[i] - ref) * 1e4 > cfg.gross_screen_bp:
                screened[i] = True
    if screened.any():
        screened_y[screened] = y_mid[screened]
        for arr in (y_mid, y_bid, y_ask, dmod, clean_mid, dirty_mid, ba_bp):
            arr[screened] = np.nan
        two_sided = two_sided & ~screened

    has_quote = np.isfinite(y_mid)
    good = two_sided & has_quote & (ba_bp <= cfg.max_ba_bp_good)

    # ihale sonucu: iyi kotasyonu olmayan seri için gözlem (spread geçmişine girer; eğriden çıkarılır)
    auction_obs = np.zeros(n, dtype=bool)
    for i, b in enumerate(bonds):
        ay = (auction_yields or {}).get(b.isin)
        if ay is not None and np.isfinite(ay) and not good[i]:
            t, a = cfs[i]
            y = ay / 100.0
            y_mid[i] = y
            dirty_mid[i] = float(np.sum(a / (1.0 + y) ** t))
            clean_mid[i] = dirty_mid[i] - acc[i]
            dmod[i] = mod_duration(t, a, y)
            ba_bp[i] = cfg.auction_ba_bp
            y_bid[i], y_ask[i] = y + cfg.auction_ba_bp / 2e4, y - cfg.auction_ba_bp / 2e4
            has_quote[i] = good[i] = two_sided[i] = auction_obs[i] = True

    eff_ba = np.where(two_sided, np.maximum(ba_bp, cfg.ba_floor_bp), cfg.last_only_ba_bp)
    w = 1.0 / eff_ba
    if cfg.volume_weight > 0:
        v = np.nan_to_num(vol, nan=0.0)
        pos = v[v > 0]
        if len(pos):
            w = w * (1.0 + cfg.volume_weight * np.log1p(v / np.median(pos)))
    ff = np.array([(free_float or {}).get(b.isin, 1.0) for b in bonds], dtype=float)
    w = w * ff ** cfg.free_float_power
    w = np.where(has_quote, w, 0.0)
    bench = np.array([b.isin in benchmarks for b in bonds], dtype=bool)
    excl = np.array([b.isin in (exclude or set()) for b in bonds], dtype=bool)
    bench = bench & ~excl  # olay günü gösterge de olsa eğriyi çekmesin

    anchor_cont = None
    if anchor_pct is not None and np.isfinite(anchor_pct):
        anchor_cont = 365.0 * np.log1p(anchor_pct / 100.0 / 365.0)

    return Snapshot(date=date, settle=settle, bonds=bonds, block=block, accrued=acc, bid=bid, ask=ask,
                    clean_mid=clean_mid, dirty_mid=dirty_mid, y_mid=y_mid, y_bid=y_bid, y_ask=y_ask,
                    ba_bp=ba_bp, dmod=dmod, volume=vol, has_quote=has_quote, good=good, benchmark=bench,
                    weight=w, anchor_cont=anchor_cont, event_excl=excl, free_float=ff,
                    auction_obs=auction_obs, screened=screened, screened_y=screened_y)
