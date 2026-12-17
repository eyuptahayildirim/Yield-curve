"""Ham veri okuma: Bloomberg'den gelen CSV / Excel / Parquet dosyaları.

Beklenen yapı VERI_FORMATI.md'de. Okuyucu toleranslıdır:
- ',' veya ';' ayırıcı, '.' veya ',' ondalık (Türkçe Excel) otomatik algılanır
- Kolon adları büyük/küçük harf ve yaygın Bloomberg adlarıyla eşlenir
- Ayrı tarih + saat kolonları birleştirilir
Çıktı: UTC zaman indeksli, kolonları bid, ask (+ varsa bid_size, ask_size) olan DataFrame.
"""
from __future__ import annotations

import glob
import re
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import DataConfig

ALIASES = {
    "timestamp": ["timestamp", "timestamp_utc", "datetime", "dates", "date_time", "time_utc", "zaman"],
    "date": ["date", "tarih"],
    "time": ["time", "saat"],
    "bid": ["bid", "px_bid", "bid_price", "bid price", "alis"],
    "ask": ["ask", "px_ask", "ask_price", "ask price", "offer", "satis"],
    "bid_size": ["bid_size", "bid size", "size_bid", "bid_sz"],
    "ask_size": ["ask_size", "ask size", "size_ask", "ask_sz"],
    "last": ["last", "last_price", "px_last", "last trade", "last_trade", "trade", "son"],
    # isteğe bağlı ek veriler (varsa model kullanır)
    "dxy": ["dxy", "dxy index", "dxy_index"],
    "us2y": ["us2y", "usgg2yr", "usgg2yr index", "ust2y"],
    "de2y": ["de2y", "gdbr2", "gdbr2 index", "bund2y"],
    "vol1m": ["vol1m", "eurusdv1m", "eurusdv1m curncy", "atm_vol_1m"],
}
OPTIONAL = ["bid_size", "ask_size", "last", "dxy", "us2y", "de2y", "vol1m"]


def _rename(df: pd.DataFrame) -> pd.DataFrame:
    lower = {c: str(c).strip().lower() for c in df.columns}
    mapping = {}
    for std, names in ALIASES.items():
        for orig, low in lower.items():
            if low in names and orig not in mapping:
                mapping[orig] = std
                break
    return df.rename(columns=mapping)


def _read_csv(path: str) -> pd.DataFrame:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        head = f.readline()
    sep = ";" if head.count(";") > head.count(",") else ","
    decimal = "," if sep == ";" else "."
    return pd.read_csv(path, sep=sep, decimal=decimal, encoding="utf-8-sig")


def _sheet_series(df: pd.DataFrame) -> pd.Series | None:
    """BDH çıktısı gibi 'tarih + değer' sayfasından zaman serisi çıkarır (ilk tarih kolonu + Close/son sayı kolonu)."""
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.shape[1] < 2:
        return None
    tcol = df.columns[0]
    lower = {str(c).strip().lower(): c for c in df.columns[1:]}
    vcol = next((lower[k] for k in ("close", "value", "px_last", "bid", "ask", "last_price") if k in lower), None)
    if vcol is None:
        num = [c for c in df.columns[1:] if pd.to_numeric(df[c], errors="coerce").notna().mean() > 0.9]
        if not num:
            return None
        vcol = num[0]
    return pd.Series(pd.to_numeric(df[vcol], errors="coerce").to_numpy(), index=df[tcol].astype(str))


def _read_workbook(path: str) -> pd.DataFrame:
    """Tek sayfada timestamp/bid/ask varsa onu, yoksa 'Bid*', 'Ask*' (ve isteğe bağlı ek) sayfalarını birleştirir.

    Bloomberg Excel şablonu (bloomberg/EURUSD_bloomberg_sablon.xlsx) her alanı ayrı sayfaya BDH ile çeker;
    sayfa adı kolon adı olur (Bid_1dk → bid, Ask_1dk → ask, DXY → dxy …).
    """
    sheets = pd.read_excel(path, sheet_name=None)
    for name, df in sheets.items():
        d = _rename(df)
        if {"bid", "ask"} <= set(d.columns) and ({"timestamp", "date"} & set(d.columns)):
            return d
    parts = {}
    for name, df in sheets.items():
        key = str(name).strip().lower().split("_")[0].split(" ")[0]
        std = next((k for k, names in ALIASES.items() if key in names or key == k), None)
        if std in ("bid", "ask", *OPTIONAL):
            s = _sheet_series(df)
            if s is not None:
                parts[std] = s[~s.index.duplicated(keep="last")]
    if not {"bid", "ask"} <= set(parts):
        raise ValueError(f"{path}: bid/ask bulunamadı. Sayfalar: {list(sheets)}")
    out = pd.DataFrame(parts)
    out.index.name = "timestamp"
    return out.reset_index()


def read_file(path: str) -> pd.DataFrame:
    ext = Path(path).suffix.lower()
    if ext == ".csv":
        df = _read_csv(path)
    elif ext in (".xlsx", ".xlsm", ".xls"):
        df = _read_workbook(path)
    elif ext == ".parquet":
        df = pd.read_parquet(path)  # pyarrow gerekir
    else:
        raise ValueError(f"Desteklenmeyen dosya: {path}")
    return _rename(df)


def normalize(df: pd.DataFrame, cfg: DataConfig) -> pd.DataFrame:
    if "timestamp" not in df.columns:
        if {"date", "time"} <= set(df.columns):
            df["timestamp"] = df["date"].astype(str) + " " + df["time"].astype(str)
        elif "date" in df.columns:
            df["timestamp"] = df["date"]
        else:
            raise ValueError(f"Zaman kolonu bulunamadı. Kolonlar: {list(df.columns)}")
    for c in ("bid", "ask"):
        if c not in df.columns:
            raise ValueError(f"'{c}' kolonu yok. Kolonlar: {list(df.columns)}")

    raw = df["timestamp"]
    first = str(raw.iloc[0]) if len(raw) else ""
    if re.match(r"^\d{4}-\d{2}-\d{2}", first):
        # önerilen format; pandas 2'de "ISO8601" hızlı yol, pandas 1.x (Anaconda 2022.05) zaten ISO'yu hızlı tanır
        iso = {"format": "ISO8601"} if int(pd.__version__.split(".")[0]) >= 2 else {}
        ts = pd.to_datetime(raw, errors="coerce", **iso)
    else:
        ts = pd.to_datetime(raw, dayfirst=bool(re.match(r"^\d{1,2}[./]\d{1,2}[./]\d{4}", first)), errors="coerce")
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize(cfg.source_timezone, ambiguous="NaT", nonexistent="NaT")
    ts = ts.dt.tz_convert("UTC")

    keep = [c for c in ("bid", "ask", *OPTIONAL) if c in df.columns]
    out = df[keep].apply(pd.to_numeric, errors="coerce")
    out.index = ts
    out = out[out.index.notna()]
    extra = [c for c in out.columns if c in ("dxy", "us2y", "de2y", "vol1m")]
    if extra:   # yavaş seriler (dakikalık/saatlik) bid/ask satırlarına ileri taşınır
        out = out.sort_index()
        out[extra] = out[extra].ffill()
    out = out.dropna(subset=["bid", "ask"])
    out = out[(out["ask"] > out["bid"]) & (out["bid"] > 0)]
    out = out[(out["ask"] - out["bid"]) <= cfg.max_spread_pips * cfg.pip]
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out.index.name = "timestamp"
    return out


DATA_EXT = {".csv", ".xlsx", ".xlsm", ".xls", ".parquet"}


def data_files(folder: str, pattern: str = "*.*") -> list[str]:
    return sorted(p for p in glob.glob(str(Path(folder) / pattern))
                  if Path(p).suffix.lower() in DATA_EXT and not Path(p).name.startswith("~$"))


def load_ticks(cfg: DataConfig, paths: list[str] | None = None) -> pd.DataFrame:
    paths = paths or data_files(cfg.raw_dir, cfg.file_glob)
    if not paths:
        raise FileNotFoundError(f"{cfg.raw_dir} içinde {cfg.file_glob} bulunamadı")
    frames = [normalize(read_file(p), cfg) for p in paths]
    df = pd.concat(frames).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df


def summarize(df: pd.DataFrame, cfg: DataConfig) -> dict:
    spread = (df["ask"] - df["bid"]) / cfg.pip
    gaps = df.index.to_series().diff().dt.total_seconds()
    return {
        "rows": int(len(df)),
        "start": str(df.index[0]),
        "end": str(df.index[-1]),
        "median_spread_pips": float(np.median(spread)),
        "median_gap_sec": float(gaps.median()),
        "gaps_over_1h": int((gaps > 3600).sum()),
        "has_sizes": "bid_size" in df.columns,
        "extra_columns": [c for c in df.columns if c not in ("bid", "ask")],
    }
