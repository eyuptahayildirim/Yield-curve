"""Gerçek veri gelene kadar kullanılan sentetik saniyelik EURUSD bid/ask üreticisi.

Rejim değiştiren (trend / ortalamaya dönüş / sakin) bir süreç, gün içi
volatilite ve spread döngüsü, hafta sonu boşlukları içerir. Gerçek piyasa
değildir; sadece boru hattını uçtan uca test etmek içindir.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def generate(days: int = 40, start: str = "2025-01-06", seed: int = 1, start_mid: float = 1.08) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    bdays = pd.bdate_range(start, periods=days, tz="UTC")
    frames = []
    mid = start_mid
    regime, drift, kappa, anchor = 0, 0.0, 0.0, mid
    for d in bdays:
        idx = pd.date_range(d, periods=86400, freq="s")
        hours = idx.hour.values + idx.minute.values / 60
        # Londra/NY saatlerinde volatilite yüksek, Asya'da düşük
        intraday = 0.5 + 0.9 * np.exp(-((hours - 14.5) ** 2) / 18) + 0.3 * np.exp(-((hours - 8.5) ** 2) / 4)
        sigma = 0.6e-5 * intraday
        n = len(idx)
        out = np.empty(n)
        for i0 in range(0, n, 1800):  # her 30 dk rejim değişebilir
            if rng.random() < 0.15:
                regime = rng.integers(0, 3)
                drift = rng.normal(0, 1.5e-7) if regime == 0 else 0.0
                kappa = 2e-4 if regime == 1 else 0.0
                anchor = mid
            seg = slice(i0, min(i0 + 1800, n))
            eps = rng.standard_normal(seg.stop - seg.start) * sigma[seg]
            for j, e in enumerate(eps):
                mid += drift + kappa * (anchor - mid) + e
                out[seg.start + j] = mid
        spread_pips = 0.6 + 0.8 * (1 - intraday / intraday.max()) + rng.exponential(0.1, n)
        half = spread_pips * 1e-4 / 2
        df = pd.DataFrame({"bid": out - half, "ask": out + half,
                           "bid_size": rng.integers(1, 20, n) * 1_000_000,
                           "ask_size": rng.integers(1, 20, n) * 1_000_000}, index=idx)
        # her saniye kotasyon gelmez: %35'ini at
        frames.append(df[rng.random(n) > 0.35])
    out = pd.concat(frames)
    out.index.name = "timestamp"
    return out


def write_weekly_csv(df: pd.DataFrame, out_dir: str) -> list[str]:
    """Önerilen formatla (haftalık CSV) yazar; gerçek Bloomberg dosyaları da böyle olmalı."""
    from pathlib import Path

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    paths = []
    for wk, g in df.groupby(df.index.tz_localize(None).to_period("W-SUN").astype(str)):
        p = Path(out_dir) / f"EURUSD_{g.index[0]:%Y%m%d}.csv"
        g2 = g.copy()
        g2.index = g2.index.strftime("%Y-%m-%d %H:%M:%S")
        g2.round({"bid": 6, "ask": 6}).to_csv(p, index_label="timestamp_utc")
        paths.append(str(p))
    return paths
