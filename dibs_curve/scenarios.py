"""PPK senaryo katmanı: kesikli karar olasılıkları, politika faizi yolu dağılımı, senaryo kâr/zararı.

ppk_scenarios.csv şeması:
    ppk_date,change_bp,prob
    2027-01-21,-100,0.3
    2027-01-21,-150,0.5
    2027-01-21,-200,0.2
  change_bp : o toplantıda olası karar (politika faizi değişimi, bp)
  prob      : desk'in (ya da anketin) olasılığı. Boş bırakılabilir — o zaman eşit kabul edilir.

Yapılanlar:
  1) Piyasanın ima ettiği olasılık: eğrinin o toplantı için ima ettiği ortalama değişimi (m)
     tutturacak şekilde desk olasılıkları en az bilgi değişikliğiyle (üstel eğme) ayarlanır.
     İki sonuçlu toplantıda bu, p = (m - b) / (a - b) formülüne denktir.
  2) Toplantılar bağımsız kabul edilerek kümülatif politika faizi değişiminin dağılımı
     (desk ve piyasa olasılıklarıyla) — "yörüngeler".
  3) Bir sonraki toplantı için her sonucun seri bazında kâr/zararı (1 milyon TL nominal, spread sabit).
     Sürpriz = sonuç - piyasanın ima ettiği değişim; o tarihten sonraki forward'lar kaydırılır,
     son bilinen PPK'dan sonra sürpriz scn_decay_years ile söner.
Not: Eğrideki ima edilen değişim vade primi de içerir; olasılıklar yaklaşık yorumlanmalıdır.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from .config import Config
from .curves import DiscountCurve
from .data import Snapshot


def load_scenarios_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, comment="#")
    df["ppk_date"] = pd.to_datetime(df["ppk_date"]).dt.normalize()
    if "prob" not in df:
        df["prob"] = np.nan
    return df[["ppk_date", "change_bp", "prob"]]


def tilt_to_mean(outcomes: np.ndarray, q: np.ndarray, target: float) -> np.ndarray:
    """q'ya en yakın (KL) ve ortalaması target olan dağılım: p ∝ q·exp(λ·o)."""
    o = np.asarray(outcomes, float)
    q = np.asarray(q, float)
    q = q / q.sum()
    if target <= o.min():
        p = np.zeros_like(o)
        p[np.argmin(o)] = 1.0
        return p
    if target >= o.max():
        p = np.zeros_like(o)
        p[np.argmax(o)] = 1.0
        return p
    scale = max(np.ptp(o), 1.0)

    def mean_gap(lam):
        w = q * np.exp(lam * (o - o.mean()) / scale)
        w = w / w.sum()
        return float(w @ o - target)

    lam = brentq(mean_gap, -500, 500)
    w = q * np.exp(lam * (o - o.mean()) / scale)
    return w / w.sum()


def implied_probabilities(scen: pd.DataFrame, implied: pd.DataFrame) -> pd.DataFrame:
    """implied: PPK karar tarihi -> ima_değişim_bp (ve varsa sd_bp)."""
    rows = []
    imp = implied.set_index("PPK_karar")
    for d, g in scen.groupby("ppk_date"):
        key = pd.Timestamp(d).date()
        o = g["change_bp"].to_numpy(float)
        q = g["prob"].to_numpy(float)
        if np.isnan(q).any() or q.sum() <= 0:
            q = np.full(len(o), 1.0 / len(o))
        q = q / q.sum()
        if key not in imp.index:
            continue
        m = float(imp.at[key, "ima_değişim_bp"])
        sd = float(imp.at[key, "sd_bp"]) if "sd_bp" in imp.columns else np.nan
        p = tilt_to_mean(o, q, m)
        for oi, qi, pi in zip(o, q, p):
            rows.append({"PPK_karar": key, "sonuç_bp": oi, "desk_olasılık": qi, "piyasa_ima_olasılık": pi,
                         "piyasa_ima_ortalama_bp": m, "ima_ortalama_sd_bp": sd,
                         "desk_ortalama_bp": float(q @ o)})
    return pd.DataFrame(rows)


def path_distribution(probs: pd.DataFrame) -> pd.DataFrame:
    """Toplantılar bağımsız: kümülatif değişimin olasılık dağılımı (desk ve piyasa)."""
    if probs.empty:
        return probs
    out = []
    dist_d = {0.0: 1.0}
    dist_m = {0.0: 1.0}
    for key, g in probs.groupby("PPK_karar", sort=True):
        nd, nm = {}, {}
        for c, pc in dist_d.items():
            for o, p in zip(g["sonuç_bp"], g["desk_olasılık"]):
                nd[c + o] = nd.get(c + o, 0.0) + pc * p
        for c, pc in dist_m.items():
            for o, p in zip(g["sonuç_bp"], g["piyasa_ima_olasılık"]):
                nm[c + o] = nm.get(c + o, 0.0) + pc * p
        dist_d, dist_m = nd, nm
        for lvl in sorted(set(dist_d) | set(dist_m)):
            out.append({"PPK_karar": key, "kümülatif_değişim_bp": lvl,
                        "desk_olasılık": dist_d.get(lvl, 0.0), "piyasa_olasılık": dist_m.get(lvl, 0.0)})
    df = pd.DataFrame(out)
    return df[(df["desk_olasılık"] > 1e-4) | (df["piyasa_olasılık"] > 1e-4)]


def _shift_df(curve: DiscountCurve, t_eff: float, t_last: float, surprise: float, decay: float):
    """Forward'lara sürpriz kaydırması uygulanmış iskonto fonksiyonu (sürekli bileşik ondalık)."""

    def integral(t):
        t = np.asarray(t, float)
        a = np.clip(t, t_eff, max(t_last, t_eff)) - t_eff  # düz bölüm
        tail = np.maximum(t - max(t_last, t_eff), 0.0)
        return surprise * (a + decay * (1 - np.exp(-tail / decay)))

    return lambda t: curve.df(t) * np.exp(-integral(t))


def scenario_pnl(snap: Snapshot, curve: DiscountCurve, cfg: Config, ppk_eff_date, implied_bp: float,
                 outcomes_bp, desk_probs=None) -> pd.DataFrame:
    """Bir PPK için her sonucun 1 milyon TL nominal başına kâr/zararı (TL), spread sabit."""
    t_eff = (pd.Timestamp(ppk_eff_date) - snap.settle).days / 365.0
    future = [(d - snap.settle).days / 365.0 for d in cfg.ppk_effective() if d > snap.settle]
    t_last = max(future) if future else t_eff
    base = snap.block.price(curve.df)
    cols = {}
    for o in outcomes_bp:
        sur = (o - implied_bp) / 1e4  # basit ≈ sürekli (küçük kaydırma)
        dfs = _shift_df(curve, t_eff, t_last, sur, cfg.scn_decay_years)
        cols[f"sonuç_{o:+.0f}bp"] = (snap.block.price(dfs) - base) * 1e4
    df = pd.DataFrame(cols, index=snap.isins)
    if desk_probs is not None:
        p = np.asarray(desk_probs, float)
        p = p / p.sum()
        df["desk_beklenen_KZ_TL"] = df.iloc[:, :len(p)].to_numpy() @ p
    df.index.name = "isin"
    return df
