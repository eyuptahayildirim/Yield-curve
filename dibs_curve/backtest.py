"""Eğrinin trading açısından sınanması.

1) Bir-dışarıda (leave-one-out) fiyatlama testi
   Seçilen günlerde, iyi kotasyonu olan her tahvil eğriden ÇIKARILIR, eğri yeniden
   kurulur ve tahvil "kotasyonu yokmuş gibi" fiyatlanır:
       tahmin = eğri getirisi + serinin o güne kadarki spread tahmini (EWMA)
   Kıyas: (a) sadece eğri, (b) son iyi kotasyonu taşımak (bayat fiyat).

2) Rich/cheap sinyal backtesti
   Sinyal: adil değer sapmasının z-skoru eşiği aşınca pozisyon aç; z ortalamaya dönünce
   ya da azami süre dolunca kapat.
   Getiri (dürüst ölçüm): sinyal modeline göre DEĞİL, fiyatlama eğrisine (gösterge
   tahvillerden kurulan, işlem yapılabilir hedge'e karşılık gelen eğri) göre spread'in
   değişimi ile ölçülür. Böylece modelin kendi hatasının ortalamaya dönmesi "kâr" gibi
   görünmez. Net = brüt - girişte ve çıkışta yarım makas.
   Olay filtresi açıkken: TCMB alımı sonrası engellenen yönde giriş yapılmaz ve REJIM
   olayından sonra z-skor istatistikleri sıfırdan başlar.

3) Kalman bir-dışarıda hatası, filtre güncellemesinin kaldıraç (leverage) değerlerinden
   ek maliyetsiz hesaplanır ve aynı örneklemde karşılaştırılır.
"""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .analytics import residual_panel, spread_panel
from .curves import PricingCurveFitter
from .pipeline import History


def loo_pricing(hist: History, every: int | None = None, warmup: int | None = None,
                verbose: bool = True) -> pd.DataFrame:
    cfg = hist.cfg
    every = every or cfg.loo_every_n_days
    warmup = warmup or cfg.loo_warmup_days
    S = spread_panel(hist)
    Y = hist.panel("y_mkt")
    G = hist.panel("good").eq(True)
    fitter = PricingCurveFitter(cfg)
    dates = hist.dates[warmup::every]
    rows = []
    t0 = time.time()
    for k, d in enumerate(dates):
        snap, full = hist.snaps[d], hist.pc[d]
        for i, b in enumerate(snap.bonds):
            if not snap.good[i]:
                continue
            past = S[b.isin].loc[: d - pd.Timedelta(days=1)].dropna() if b.isin in S else pd.Series(dtype=float)
            if past.empty:
                continue
            ex = np.zeros(len(snap.bonds), dtype=bool)
            ex[i] = True
            fit = fitter.fit(snap, init=full.params, exclude=ex, init_prem=getattr(snap, "prior_prem", None) or 0.0,
                             prior_prem=getattr(snap, "prior_prem", None))
            y_curve = fit.y_model[i]
            s_hat = float(past.ewm(halflife=pd.Timedelta(days=cfg.spread_halflife_days), times=past.index)
                          .mean().iloc[-1])
            g_past = G[b.isin].loc[: d - pd.Timedelta(days=1)]
            last_good = g_past[g_past].index.max() if g_past.any() else None
            y_stale = Y.at[last_good, b.isin] if last_good is not None else np.nan
            age = int(np.busday_count(pd.Timestamp(last_good).date(), pd.Timestamp(d).date())) if last_good is not None else np.nan
            y_true = snap.y_mid[i]
            rows.append({
                "date": d, "isin": b.isin, "gösterge": bool(snap.benchmark[i]),
                "vadeye_yil": (b.maturity - snap.settle).days / 365.0,
                "makas_bp": snap.ba_bp[i], "son_kotasyondan_gün": age,
                "hata_model_bp": (y_true - (y_curve + s_hat / 1e4)) * 1e4,
                "hata_sadece_eğri_bp": (y_true - y_curve) * 1e4,
                "hata_bayat_fiyat_bp": (y_true - y_stale) * 1e4,
            })
        if verbose and (k % 5 == 0 or k == len(dates) - 1):
            print(f"  LOO {k + 1}/{len(dates)} gün  ({time.time() - t0:.0f}s)")
    return pd.DataFrame(rows)


def attach_kalman_loo(loo: pd.DataFrame, hist: History) -> pd.DataFrame:
    if loo.empty or not hist.kf:
        return loo
    k = hist.long[["date", "isin", "kf_loo_bp"]].rename(columns={"kf_loo_bp": "hata_kalman_bp"})
    return loo.merge(k, on=["date", "isin"], how="left")


def loo_summary(loo: pd.DataFrame) -> pd.DataFrame:
    cols = [("hata_model_bp", "model"), ("hata_sadece_eğri_bp", "sadece_eğri"),
            ("hata_bayat_fiyat_bp", "bayat_fiyat")]
    if "hata_kalman_bp" in loo:
        cols.insert(0, ("hata_kalman_bp", "kalman"))

    def stats(g):
        out = {"gözlem": len(g)}
        for c, lab in cols:
            x = g[c].dropna()
            out[f"MAE_{lab}"] = x.abs().mean()
            out[f"RMSE_{lab}"] = np.sqrt((x ** 2).mean())
        out["ort_makas_bp"] = g["makas_bp"].mean()
        return pd.Series(out)

    parts = {"TÜMÜ": stats(loo)}
    for flag, lab in [(True, "göstergeler"), (False, "gösterge_dışı")]:
        g = loo[loo["gösterge"] == flag]
        if len(g):
            parts[lab] = stats(g)
    bins = [0, 1, 3, 10, 10_000]
    labels = ["bayatlık 1 gün", "2-3 gün", "4-10 gün", ">10 gün"]
    cut = pd.cut(loo["son_kotasyondan_gün"], bins=bins, labels=labels)
    for lab in labels:
        g = loo[cut == lab]
        if len(g):
            parts[lab] = stats(g)
    return pd.DataFrame(parts).T


def _segment_ids(index: pd.DatetimeIndex, starts: list) -> np.ndarray:
    seg = np.zeros(len(index), dtype=int)
    for s0 in sorted(starts):
        seg += (index >= s0).astype(int)
    return seg


def signal_backtest(hist: History, col: str = "y_pc", z_entry: float | None = None,
                    cost_mult: float | None = None, use_events: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    cfg = hist.cfg
    z_entry = cfg.z_entry if z_entry is None else z_entry
    cost_mult = cfg.cost_mult if cost_mult is None else cost_mult
    R = residual_panel(hist, col)
    P = spread_panel(hist).reindex(index=R.index, columns=R.columns)  # PnL ölçümü
    BA = hist.panel("ba_bp").where(hist.panel("good").eq(True))
    cal = hist.events if use_events and hist.events is not None and not hist.events.empty else None
    blocks_by_date = {d: cal.signal_blocks(d) for d in R.index} if cal is not None else {}
    regimes = cal.df[cal.df["type"] == "REJIM"] if cal is not None else None
    trades = []
    for isin in R.columns:
        r = R[isin]
        pnl_s = P[isin]
        ba = BA[isin]
        hist_r = r.shift(1)  # bugünü dışarıda bırakmak için dünkü bilgiyle istatistik
        if regimes is not None and len(regimes):
            starts = list(regimes[(regimes["isin"] == "") | (regimes["isin"] == isin)]["date"])
            seg = pd.Series(_segment_ids(r.index, starts), index=r.index)
            g = hist_r.groupby(seg)
            mu = g.transform(lambda x: x.rolling(cfg.z_window, min_periods=cfg.z_min_periods).mean())
            sd = g.transform(lambda x: x.rolling(cfg.z_window, min_periods=cfg.z_min_periods).std())
        else:
            mu = hist_r.rolling(cfg.z_window, min_periods=cfg.z_min_periods).mean()
            sd = hist_r.rolling(cfg.z_window, min_periods=cfg.z_min_periods).std()
        z = (r - mu) / sd
        edge = r - mu
        pos, entry = 0, None
        for k, d in enumerate(r.index):
            if not np.isfinite(r.iloc[k]):
                continue
            if pos == 0:
                if (np.isfinite(z.iloc[k]) and abs(z.iloc[k]) >= z_entry
                        and np.isfinite(ba.iloc[k]) and abs(edge.iloc[k]) >= cost_mult * ba.iloc[k]):
                    direction = 1 if edge.iloc[k] > 0 else -1
                    blk = blocks_by_date.get(d, {}).get(isin)
                    if blk is not None and blk[0] == ("AL" if direction > 0 else "SAT"):
                        continue
                    pos = direction
                    entry = (k, d, r.iloc[k], ba.iloc[k], z.iloc[k], pnl_s.iloc[k])
            else:
                held = k - entry[0]
                zz = z.iloc[k]
                exit_now = (np.isfinite(zz) and pos * zz <= cfg.z_exit) or held >= cfg.max_hold_days
                if exit_now and np.isfinite(ba.iloc[k]) and np.isfinite(pnl_s.iloc[k]):
                    gross = pos * (entry[5] - pnl_s.iloc[k])
                    pnl = gross - entry[3] / 2 - ba.iloc[k] / 2
                    trades.append({"isin": isin, "giriş": entry[1], "çıkış": d, "yön": "AL" if pos > 0 else "SAT",
                                   "giriş_z": entry[4], "gün": held, "giriş_sapma_bp": entry[2],
                                   "çıkış_sapma_bp": r.iloc[k], "brüt_bp": gross,
                                   "maliyet_bp": entry[3] / 2 + ba.iloc[k] / 2, "net_bp": pnl})
                    pos, entry = 0, None
    T = pd.DataFrame(trades)
    if T.empty:
        return T, pd.DataFrame()
    summ = T.groupby("isin").agg(işlem=("net_bp", "size"), isabet=("net_bp", lambda x: (x > 0).mean()),
                                 ort_net_bp=("net_bp", "mean"), toplam_net_bp=("net_bp", "sum"),
                                 ort_gün=("gün", "mean"))
    tot = pd.DataFrame({"işlem": [len(T)], "isabet": [(T["net_bp"] > 0).mean()],
                        "ort_net_bp": [T["net_bp"].mean()], "toplam_net_bp": [T["net_bp"].sum()],
                        "ort_gün": [T["gün"].mean()]}, index=["TÜMÜ"])
    return T, pd.concat([tot, summ])


SOURCES = {"pc": ("y_pc", "gösterge eğrisine spread"), "fv": ("y_fv", "adil değer sapması"),
           "sv": ("y_sv", "Svensson sapması"), "kf": ("y_kf", "Kalman eğrisine spread")}


def compare_sources(hist: History) -> pd.DataFrame:
    rows = []
    variants = [(k, c, lab, False) for k, (c, lab) in SOURCES.items() if k != "kf" or hist.kf]
    if hist.events is not None and not hist.events.empty:
        variants += [(f"{k}+olay", SOURCES[k][0], SOURCES[k][1] + " + olay filtresi", True)
                     for k in ("pc", "kf") if k != "kf" or hist.kf]
    for key, col, lab, ev in variants:
        T, S = signal_backtest(hist, col, use_events=ev)
        if S.empty:
            rows.append({"kaynak": key, "açıklama": lab, "işlem": 0})
            continue
        r = S.loc["TÜMÜ"].to_dict()
        r.update({"kaynak": key, "açıklama": lab, "ort_brüt_bp": T["brüt_bp"].mean(),
                  "ort_maliyet_bp": T["maliyet_bp"].mean()})
        rows.append(r)
    cols = ["kaynak", "açıklama", "işlem", "isabet", "ort_brüt_bp", "ort_maliyet_bp", "ort_net_bp",
            "toplam_net_bp", "ort_gün"]
    return pd.DataFrame(rows).reindex(columns=cols).set_index("kaynak")


def sensitivity(hist: History, source: str = "pc", z_list=(1.0, 1.5, 2.0), cost_list=(1.0, 1.5, 2.0),
                use_events: bool = False) -> pd.DataFrame:
    """Parametre duyarlılığı. DİKKAT: en iyi hücreyi seçmek geçmişe aşırı uyum riskidir."""
    col = SOURCES[source][0]
    rows = []
    for z in z_list:
        for c in cost_list:
            T, S = signal_backtest(hist, col, z_entry=z, cost_mult=c, use_events=use_events)
            if S.empty:
                rows.append({"z_giriş": z, "maliyet_katı": c, "işlem": 0})
                continue
            r = S.loc["TÜMÜ"]
            rows.append({"z_giriş": z, "maliyet_katı": c, "işlem": int(r["işlem"]), "isabet": r["isabet"],
                         "ort_net_bp": r["ort_net_bp"], "toplam_net_bp": r["toplam_net_bp"]})
    return pd.DataFrame(rows)
