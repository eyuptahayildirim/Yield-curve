"""Özellikler ve olay sırası.

Her özellik bir "piyasa olayı"nın şiddetini ölçer (z-skoru). Kuantum-biliş
modeli için sadece büyüklük değil, olayların hangi SIRAYLA yaşandığı da
gerekir: her özellik için en son |z| > eşik olduğu andan bu yana geçen süre
(`age_*`) hesaplanır; model dönmeleri eskiden yeniye bu sırayla uygular.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import FeatureConfig

FEATURES = ["mom", "rev", "volshock", "spread", "imbalance", "macro"]


def _znorm(x: pd.Series, win: int = 1440, demean: bool = False) -> pd.Series:
    mp = min(240, win)
    if demean:
        x = x - x.rolling(win, min_periods=mp).mean()
    return x / x.rolling(1440, min_periods=240).std()


def build_features(bars: pd.DataFrame, cfg: FeatureConfig) -> pd.DataFrame:
    lm = np.log(bars["mid"])
    f = pd.DataFrame(index=bars.index)
    f["mom"] = _znorm(lm - lm.shift(cfg.mom_window))
    ema = lm.ewm(span=cfg.ema_window, adjust=False).mean()
    f["rev"] = _znorm(lm - ema)
    vs = bars["rv"].rolling(cfg.vol_short).mean()
    vl = bars["rv"].rolling(cfg.vol_long).mean()
    f["volshock"] = _znorm(np.log((vs + 1e-14) / (vl + 1e-14)), demean=True)
    f["spread"] = _znorm(bars["spread"], cfg.spread_window, demean=True)
    if "imbalance" in bars.columns:
        f["imbalance"] = _znorm(bars["imbalance"].rolling(5).mean(), demean=True)
    else:
        f["imbalance"] = 0.0
    # makro: ABD-Almanya 2y faiz farkı değişimi (yükselirse USD lehine → EURUSD aşağı) ve DXY değişimi
    W = cfg.macro_window
    macro = pd.Series(0.0, index=bars.index)
    n_src = 0
    if {"us2y", "de2y"} <= set(bars.columns):
        spread = bars["us2y"] - bars["de2y"]
        macro = macro - _znorm(spread - spread.shift(W)).fillna(0)
        n_src += 1
    if "dxy" in bars.columns:
        ld = np.log(bars["dxy"])
        macro = macro - _znorm(ld - ld.shift(W)).fillna(0)
        n_src += 1
    f["macro"] = macro / max(n_src, 1)
    f = f.clip(-cfg.clip_z, cfg.clip_z)

    # olay yaşı: en son |z| > eşik olduğundan beri kaç bar geçti
    n = len(f)
    pos = np.arange(n)
    for k in FEATURES:
        flag = (f[k].abs() > cfg.salience_z).to_numpy()
        last = np.maximum.accumulate(np.where(flag, pos, -10**9))
        f[f"age_{k}"] = np.minimum(pos - last, cfg.salience_lookback + 1)
        # olayın yönü: son eşik aşımındaki işaret (QQ testi için "evet/hayır" cevabı)
        f[f"sign_{k}"] = np.sign(f[k].where(flag)).ffill().fillna(0.0).to_numpy()

    # etiket: H dk sonra mid yukarıda mı? (zaman boşluğu varsa geçersiz)
    H = cfg.horizon
    fut_mid = bars["mid"].shift(-H)
    fut_t = bars.index.to_series().shift(-H)
    valid = (fut_t - bars.index.to_series()) == pd.Timedelta(minutes=H)
    f["fwd_ret"] = np.where(valid, np.log(fut_mid / bars["mid"]), np.nan)
    f["y"] = np.where(valid, (f["fwd_ret"] > 0).astype(float), np.nan)
    return f


def event_order(f: pd.DataFrame) -> np.ndarray:
    """(N, K) indeks dizisi: her satır için özelliklerin uygulanma sırası, eskiden yeniye."""
    ages = f[[f"age_{k}" for k in FEATURES]].to_numpy()
    # büyük yaş = eski olay = önce uygulanır; eşitlikte sabit sıra
    return np.argsort(-ages, axis=1, kind="stable")


def precedence(order: np.ndarray) -> np.ndarray:
    """(N, K*(K-1)/2): her (i<j) çifti için +1 = i önce yaşandı, -1 = j önce."""
    rank = np.argsort(order, axis=1)
    k = order.shape[1]
    cols = [np.sign(rank[:, j] - rank[:, i]) for i in range(k) for j in range(i + 1, k)]
    return np.column_stack(cols).astype(float)


def model_inputs(f: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    X = f[FEATURES].to_numpy(dtype=float)
    return np.nan_to_num(X), event_order(f)
