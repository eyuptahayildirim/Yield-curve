"""Tahvil nakit akışları, işlemiş faiz ve getiri <-> fiyat dönüşümleri.

Konvansiyonlar (kod içinde tutarlı olacak şekilde seçildi):
  * Zaman: ACT/365, takas (valör) tarihinden itibaren yıl.
  * Getiri: yıllık bileşik, ACT/365  ->  P_kirli = sum CF / (1+y)^t
    (Türkiye'deki "bileşik getiri" kotasyonuna yakın; Bloomberg'in YLD_YTM
    alanlarıyla birebir aynı olmayabilir, ama tüm sapmalar bu konvansiyonla
    hesaplandığı için kendi içinde tutarlıdır.)
  * Kupon takvimi (Hazine): kupon dönemi 364 / yıllık kupon sayısı gün — 6 ayda bir kupon = 182 gün
    (26 hafta; bu yüzden vadeler ve kupon günleri hep aynı haftanın gününe, çarşambaya denk gelir).
    Kupon tarihleri vadeden geriye 182'şer gün sayılarak bulunur (takvim ayı değil).
  * Kupon tutarı: yıllık kupon oranı / yıllık kupon sayısı (100 nominal başına; ör. %33,26 -> 16,63).
  * İşlemiş faiz: dönem kuponu * (valör - önceki kupon) / dönem günü (182).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import brentq

DAYS_IN_YEAR = 365.0
COUPON_YEAR_DAYS = 364  # Hazine kupon yılı: 2 kupon -> 182 gün, 4 kupon -> 91 gün, 1 kupon -> 364 gün


def coupon_period_days(freq: int) -> int:
    return int(round(COUPON_YEAR_DAYS / max(int(freq), 1)))

CURVE_KINDS = ("FIXED", "ZERO")  # nominal eğriye giren türler


@dataclass
class Bond:
    isin: str
    name: str
    maturity: pd.Timestamp
    coupon: float = 0.0  # yıllık kupon, yüzde (ör. 26.2)
    freq: int = 2  # yıllık kupon sayısı; 0 = kuponsuz
    kind: str = "FIXED"  # FIXED / ZERO / CPI / FLOAT / OTHER
    issue_date: pd.Timestamp | None = None
    amt_out: float = np.nan

    def __post_init__(self):
        self.maturity = pd.Timestamp(self.maturity).normalize()
        if self.issue_date is not None and not pd.isna(self.issue_date):
            self.issue_date = pd.Timestamp(self.issue_date).normalize()
        else:
            self.issue_date = None
        if self.coupon is None or pd.isna(self.coupon):
            self.coupon = 0.0
        if self.freq is None or pd.isna(self.freq):
            self.freq = 0
        self.freq = int(self.freq)
        if self.coupon == 0 or self.freq == 0:
            self.freq = 0

    @property
    def is_zero(self) -> bool:
        return self.freq == 0

    def prev_next_coupon(self, settle) -> tuple:
        """(önceki kupon, sonraki kupon) tarihleri — kontrol için (kuponsuzda (None, vade))."""
        settle = pd.Timestamp(settle).normalize()
        if self.is_zero:
            return None, self.maturity
        step = pd.Timedelta(days=coupon_period_days(self.freq))
        k = int(np.floor((self.maturity - settle).days / step.days))
        nxt = self.maturity - step * k
        if nxt <= settle:
            nxt = nxt + step
        return nxt - step, nxt

    def cashflows(self, settle) -> tuple[np.ndarray, np.ndarray, float]:
        """(zamanlar [yıl], tutarlar [100 nominal], işlemiş faiz) — takas sonrası akışlar."""
        settle = pd.Timestamp(settle).normalize()
        if self.maturity <= settle:
            return np.array([]), np.array([]), 0.0
        if self.is_zero:
            t = (self.maturity - settle).days / DAYS_IN_YEAR
            return np.array([t]), np.array([100.0]), 0.0

        step = pd.Timedelta(days=coupon_period_days(self.freq))
        cpn = self.coupon / self.freq
        dates = []
        k = 0
        prev = None
        while True:
            d = self.maturity - step * k
            if d <= settle:
                prev = d
                break
            dates.append(d)
            k += 1
            if k > 400:  # emniyet
                raise ValueError(f"{self.isin}: kupon takvimi oluşturulamadı")
        dates = dates[::-1]
        nxt = dates[0]
        accrual_start = prev
        if self.issue_date is not None and self.issue_date > prev:
            accrual_start = self.issue_date
        period_days = (nxt - prev).days
        acc = cpn * max((settle - accrual_start).days, 0) / period_days
        times = np.array([(d - settle).days for d in dates], dtype=float) / DAYS_IN_YEAR
        amts = np.full(len(dates), cpn, dtype=float)
        amts[-1] += 100.0
        return times, amts, float(acc)


# ---------------------------------------------------------------- getiri araçları
def price_from_yield(times: np.ndarray, amts: np.ndarray, y: float) -> float:
    return float(np.sum(amts / (1.0 + y) ** times))


def yield_from_price(times: np.ndarray, amts: np.ndarray, dirty: float, guess: float = 0.30) -> float:
    """Yıllık bileşik getiri (ondalık). Newton, olmazsa brentq."""
    if len(times) == 0 or not np.isfinite(dirty) or dirty <= 0:
        return np.nan
    y = guess
    for _ in range(30):
        disc = (1.0 + y) ** (-times)
        f = np.sum(amts * disc) - dirty
        df = np.sum(-times * amts * disc / (1.0 + y))
        if df == 0:
            break
        step = f / df
        y_new = y - step
        if y_new <= -0.99:
            y_new = (y - 0.99) / 2
        if abs(y_new - y) < 1e-12:
            return float(y_new)
        y = y_new
    try:
        return float(brentq(lambda yy: price_from_yield(times, amts, yy) - dirty, -0.9, 20.0, xtol=1e-12))
    except ValueError:
        return np.nan


def mod_duration(times: np.ndarray, amts: np.ndarray, y: float) -> float:
    disc = amts / (1.0 + y) ** times
    p = disc.sum()
    if p <= 0:
        return np.nan
    return float(np.sum(times * disc) / p / (1.0 + y))


# ---------------------------------------------------------------- düz nakit akışı bloğu
@dataclass
class CFBlock:
    """Birçok tahvilin nakit akışlarını tek dizide tutar; hızlı fiyatlama için."""

    t: np.ndarray
    a: np.ndarray
    idx: np.ndarray
    n: int
    per_bond: list = field(default_factory=list)  # [(times, amts)] her tahvil için

    @classmethod
    def from_lists(cls, cf_list: list[tuple[np.ndarray, np.ndarray]]) -> "CFBlock":
        ts, as_, ids = [], [], []
        for i, (t, a) in enumerate(cf_list):
            ts.append(t)
            as_.append(a)
            ids.append(np.full(len(t), i, dtype=int))
        if ts:
            t = np.concatenate(ts)
            a = np.concatenate(as_)
            idx = np.concatenate(ids)
        else:
            t = a = np.array([])
            idx = np.array([], dtype=int)
        return cls(t=t, a=a, idx=idx, n=len(cf_list), per_bond=list(cf_list))

    def price(self, df_func) -> np.ndarray:
        """Kirli fiyatlar (100 nominal) — df_func(t) iskonto faktörü döndürür."""
        if self.n == 0:
            return np.array([])
        return np.bincount(self.idx, weights=self.a * df_func(self.t), minlength=self.n)

    def subset(self, mask: np.ndarray) -> "CFBlock":
        keep = [cf for cf, m in zip(self.per_bond, mask) if m]
        return CFBlock.from_lists(keep)


def model_yields(block: CFBlock, dirty: np.ndarray, guesses: np.ndarray | None = None) -> np.ndarray:
    out = np.full(block.n, np.nan)
    for i, (t, a) in enumerate(block.per_bond):
        g = 0.30 if guesses is None or not np.isfinite(guesses[i]) else guesses[i]
        out[i] = yield_from_price(t, a, dirty[i], g)
    return out
