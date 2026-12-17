"""Saniyelik kotasyonları karar barlarına (varsayılan 1 dk) toplar.

Her bar: son bid/ask (işlem fiyatı), ortalama spread, kotasyon sayısı,
bar içi gerçekleşen varyans ve (varsa) derinlik dengesizliği.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import DataConfig


def to_bars(ticks: pd.DataFrame, cfg: DataConfig) -> pd.DataFrame:
    rule = f"{cfg.bar_seconds}s"
    mid = (ticks["bid"] + ticks["ask"]) / 2
    spread = ticks["ask"] - ticks["bid"]
    r = np.log(mid).diff()

    g = ticks.resample(rule, label="right", closed="right")
    bars = pd.DataFrame({
        "bid": g["bid"].last(),
        "ask": g["ask"].last(),
        "spread": spread.resample(rule, label="right", closed="right").mean(),
        "ticks": g["bid"].count(),
        "rv": (r ** 2).resample(rule, label="right", closed="right").sum(),
    })
    if {"bid_size", "ask_size"} <= set(ticks.columns):
        imb = (ticks["bid_size"] - ticks["ask_size"]) / (ticks["bid_size"] + ticks["ask_size"])
        bars["imbalance"] = imb.resample(rule, label="right", closed="right").mean()

    for c in ("last", "dxy", "us2y", "de2y", "vol1m"):
        if c in ticks.columns:
            bars[c] = ticks[c].resample(rule, label="right", closed="right").last()

    # kısa boşlukları (≤5 bar) doldur, uzun boşluklar (hafta sonu) bar üretmesin
    bars[["bid", "ask"]] = bars[["bid", "ask"]].ffill(limit=5)
    bars = bars.dropna(subset=["bid", "ask"])
    bars["spread"] = bars["spread"].fillna(bars["ask"] - bars["bid"])
    bars["rv"] = bars["rv"].fillna(0.0)
    bars["mid"] = (bars["bid"] + bars["ask"]) / 2
    extra = [c for c in ("last", "dxy", "us2y", "de2y", "vol1m") if c in bars.columns]
    if extra:
        bars[extra] = bars[extra].ffill()
    return bars


def add_sigma(bars: pd.DataFrame, window: int = 60, pip: float = 1e-4) -> pd.DataFrame:
    """sigma_pips: son `window` barda 1 dk mid değişiminin std'si (pip). Stop / kâr al bununla ölçeklenir."""
    d = bars["mid"].diff() / pip
    bars["sigma_pips"] = d.rolling(window, min_periods=max(10, window // 3)).std()
    return bars


def attach_depth(bars: pd.DataFrame, depth: pd.DataFrame | None, bar_seconds: int = 60) -> pd.DataFrame:
    """Ekrandan okunan GS derinlik dengesizliğini (algo/depth) barlara ekler.

    Derinlik verisi olan barlarda `imbalance` onunla değiştirilir (Bloomberg bid/ask size'dan daha zengin:
    8 seviye). Olmayan barlarda varsa eski değer kalır.
    """
    if depth is None or depth.empty or "imb_top" not in depth.columns:
        return bars
    rule = f"{bar_seconds}s"
    d = depth["imb_top"].resample(rule, label="right", closed="right").mean()
    d = d.reindex(bars.index)
    if "imbalance" in bars.columns:
        bars["imbalance"] = d.fillna(bars["imbalance"])
    elif d.notna().any():
        bars["imbalance"] = d
    bars["depth_imb_all"] = depth["imb_all"].resample(rule, label="right", closed="right").mean().reindex(bars.index)
    return bars
