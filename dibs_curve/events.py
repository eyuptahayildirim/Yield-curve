"""Olay takvimi: TCMB doğrudan alımları, Hazine geri alımları, rejim değişiklikleri.

events.csv şeması (başlık satırı zorunlu):
    date,isin,type,amount_mn,yield_pct,note

type değerleri:
    TCMB_ALIM         TCMB doğrudan alım ihalesi (APİ portföyüne giren alım). amount_mn = kabul edilen
                      nominal (milyon TL), yield_pct = ihalenin ortalama BİLEŞİK getirisi (%, isteğe bağlı)
    HAZINE_GERI_ALIM  Hazine geri alım ihalesi (aynı alanlar)
    HAZINE_IHRAC      Hazine ihracı / yeniden ihraç (sadece işaretlenir)
    REJIM             Rejim değişikliği (ör. stopaj kararı). isin boşsa TÜM seriler için geçerli.
                      Spread geçmişi bu tarihten itibaren yeniden başlar.

Modeldeki etkileri:
  * Alım günü (ve ayarlanabilir birkaç gün) hedef seri eğri tahmininden çıkarılır — Merkez'in
    fiyattan bağımsız talebi eğriyi aşağı çekmesin.
  * İhale getirisi, o gün iyi kotasyonu olmayan seri için GÖZLEM olarak kullanılır (serinin spread
    geçmişine girer, eğriye girmez).
  * Alım yapılan seride birkaç iş günü "SAT (pahalı)" sinyali engellenir — Merkez'e karşı işlem yok.
  * Birikmiş alım / tedavül -> serbest dolaşım oranı; kotasyon ağırlığı bununla çarpılır.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import Config

EVENT_COLUMNS = ["date", "isin", "type", "amount_mn", "yield_pct", "note"]
PURCHASE_TYPES = ("TCMB_ALIM", "HAZINE_GERI_ALIM")


def load_events_csv(path) -> pd.DataFrame:
    df = pd.read_csv(path, comment="#")
    for c in EVENT_COLUMNS:
        if c not in df:
            df[c] = np.nan
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df["amount_mn"] = pd.to_numeric(df["amount_mn"], errors="coerce")
    df["yield_pct"] = pd.to_numeric(df["yield_pct"], errors="coerce")
    df["type"] = df["type"].astype(str).str.upper().str.strip()
    df["isin"] = df["isin"].fillna("").astype(str).str.strip()
    return df[EVENT_COLUMNS].sort_values("date").reset_index(drop=True)


def empty_events() -> pd.DataFrame:
    return pd.DataFrame(columns=EVENT_COLUMNS)


@dataclass
class EventCalendar:
    cfg: Config
    df: pd.DataFrame = field(default_factory=empty_events)

    def __post_init__(self):
        if self.df is None:
            self.df = empty_events()
        self.df = self.df.copy()
        if len(self.df):
            self.df["date"] = pd.to_datetime(self.df["date"]).dt.normalize()

    @property
    def empty(self) -> bool:
        return len(self.df) == 0

    # ------------------------------------------------------------------ yardımcı
    def _bdays_since(self, ev_date, date) -> int:
        return int(np.busday_count(pd.Timestamp(ev_date).date(), pd.Timestamp(date).date()))

    def _recent(self, date, types, max_bdays: int) -> pd.DataFrame:
        if self.empty:
            return self.df
        d = pd.Timestamp(date)
        sub = self.df[(self.df["type"].isin(types)) & (self.df["date"] <= d)]
        if sub.empty:
            return sub
        age = sub["date"].map(lambda x: self._bdays_since(x, d))
        return sub[age <= max_bdays]

    # ------------------------------------------------------------------ sorgular
    def exclude_from_curve(self, date) -> set:
        """Bugün eğri tahmininden çıkarılacak seriler."""
        sub = self._recent(date, self.cfg.event_exclude_types, self.cfg.event_exclude_days)
        return set(sub["isin"]) - {""}

    def signal_blocks(self, date) -> dict:
        """isin -> engellenen yön ('SAT' / 'AL') ve açıklama."""
        out = {}
        for typ, direction in self.cfg.event_signal_block.items():
            sub = self._recent(date, (typ,), self.cfg.event_signal_block_days)
            for r in sub.itertuples():
                if r.isin:
                    age = self._bdays_since(r.date, date)
                    out[r.isin] = (direction, f"{typ} {pd.Timestamp(r.date).date()} ({age} iş günü önce)")
        return out

    def cum_purchases(self, date) -> pd.Series:
        if self.empty:
            return pd.Series(dtype=float)
        sub = self.df[(self.df["type"].isin(PURCHASE_TYPES)) & (self.df["date"] <= pd.Timestamp(date))]
        return sub.groupby("isin")["amount_mn"].sum(min_count=1).fillna(0.0)

    def free_float(self, date, amt_out_mn: dict) -> dict:
        """isin -> serbest dolaşım oranı (0-1). Tedavül bilinmiyorsa 1."""
        cp = self.cum_purchases(date)
        out = {}
        for isin, bought in cp.items():
            tot = amt_out_mn.get(isin, np.nan)
            if tot is not None and np.isfinite(tot) and tot > 0:
                out[isin] = float(np.clip(1.0 - bought / tot, 0.05, 1.0))
        return out

    def auction_yields(self, date) -> dict:
        """Bugünkü alım ihalelerinden isin -> ortalama bileşik getiri (%)."""
        if self.empty:
            return {}
        sub = self.df[(self.df["date"] == pd.Timestamp(date)) & (self.df["type"].isin(PURCHASE_TYPES))
                      & self.df["yield_pct"].notna()]
        return {r.isin: float(r.yield_pct) for r in sub.itertuples() if r.isin}

    def regime_start(self, date, isin: str):
        """Bu seri için geçerli son rejim başlangıcı (yoksa None)."""
        if self.empty:
            return None
        sub = self.df[(self.df["type"] == "REJIM") & (self.df["date"] <= pd.Timestamp(date))
                      & ((self.df["isin"] == "") | (self.df["isin"] == isin))]
        return None if sub.empty else sub["date"].max()

    def summary(self, date, amt_out_mn: dict) -> pd.DataFrame:
        cp = self.cum_purchases(date)
        if cp.empty:
            return pd.DataFrame(columns=["isin", "birikimli_alım_mn", "tedavül_mn", "serbest_dolaşım_%"])
        rows = []
        for isin, v in cp.items():
            tot = amt_out_mn.get(isin, np.nan)
            rows.append({"isin": isin, "birikimli_alım_mn": v, "tedavül_mn": tot,
                         "serbest_dolaşım_%": 100 * (1 - v / tot) if np.isfinite(tot) and tot > 0 else np.nan})
        return pd.DataFrame(rows).set_index("isin")
