"""Strateji: model olasılığını AL / SAT önerisine (giriş, stop, kâr al, geçerlilik) çevirir.

Mantık (birkaç saatlik gün içi pozisyon):
- Düz iken: |P(yukarı) − 0.5| > entry_edge, işlem saatindeyiz ve günlük hedef/stop dolmadıysa öneri ver.
  Stop ve kâr al volatiliteye göre: σ_ufuk = σ_1dk × √(ufuk dk); sınırlar config'te.
- Pozisyondayken: stop / kâr al her bar kontrol edilir; fiyat kâr al yolunun yarısını geçince stop
  girişe çekilir (breakeven). min süre dolunca güçlü ters sinyalde kapat; max süre dolunca kapat;
  cuma akşamı her şeyi kapat.
- Günlük gerçekleşen kâr `daily_target_pips`'i (100 pip) geçince o gün yeni pozisyon açılmaz.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import pandas as pd

from ..config import StrategyConfig
from .ledger import Trade


@dataclass
class Intent:
    action: str   # "OPEN_LONG", "OPEN_SHORT", "CLOSE"
    reason: str
    sl_px: float = float("nan")
    tp_px: float = float("nan")


@dataclass
class Recommendation:
    """Ekranda gösterilen öneri. action: AL, SAT, BEKLE veya POZİSYONDA."""
    ts: str
    action: str
    p_up: float
    entry: float = float("nan")
    stop_loss: float = float("nan")
    take_profit: float = float("nan")
    sl_pips: float = float("nan")
    tp_pips: float = float("nan")
    valid_until: str = ""
    reason: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        return {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in d.items()}


class HoldingStrategy:
    def __init__(self, cfg: StrategyConfig, pip: float = 1e-4, horizon_min: int = 120):
        self.cfg = cfg
        self.pip = pip
        self.horizon = horizon_min

    def in_hours(self, ts: pd.Timestamp) -> bool:
        lo, hi = self.cfg.trade_hours_utc
        if ts.weekday() == 4 and ts.hour >= self.cfg.friday_flat_hour_utc - 2:
            return False  # cuma kapanışa 2 saatten az kala yeni pozisyon yok
        return lo <= ts.hour < hi and ts.weekday() < 5

    def levels(self, sigma_pips: float) -> tuple[float, float]:
        """(stop pip, kâr al pip) volatiliteye göre."""
        c = self.cfg
        s_h = (sigma_pips if sigma_pips and not math.isnan(sigma_pips) else 1.0) * math.sqrt(self.horizon)
        sl = min(max(c.sl_sigma * s_h, c.sl_min_pips), c.sl_max_pips)
        tp = min(max(c.tp_sigma * s_h, c.tp_min_pips, sl * c.min_reward_risk), c.tp_max_pips)
        return round(sl, 1), round(tp, 1)

    def day_blocked(self, day_pips: float, open_pips: float = 0.0, day_trades: int = 0) -> str:
        c = self.cfg
        if c.max_trades_per_day and day_trades >= c.max_trades_per_day:
            return f"günlük işlem sayısı ({c.max_trades_per_day}) doldu"
        if c.daily_target_pips and day_pips >= c.daily_target_pips:
            return f"günlük hedef ({c.daily_target_pips:.0f} pip) tamam"
        if c.daily_stop_pips and day_pips + open_pips <= -c.daily_stop_pips:
            return f"günlük zarar durdurma (−{c.daily_stop_pips:.0f} pip)"
        return ""

    def decide(self, ts: pd.Timestamp, p_up: float, bid: float, ask: float,
               open_trade: Trade | None, last_close_ts: pd.Timestamp | None,
               sigma_pips: float = float("nan"), day_pips: float = 0.0,
               day_trades: int = 0) -> tuple[Intent | None, Recommendation]:
        edge = p_up - 0.5
        c = self.cfg
        rec = Recommendation(str(ts), "BEKLE", round(float(p_up), 4))

        if open_trade is None:
            if last_close_ts is not None and (ts - last_close_ts) < pd.Timedelta(minutes=c.cooldown_min):
                rec.reason = "kapanış sonrası bekleme"
                return None, rec
            if not self.in_hours(ts):
                rec.reason = "işlem saati dışında"
                return None, rec
            blocked = self.day_blocked(day_pips, 0.0, day_trades)
            if blocked:
                rec.reason = blocked
                return None, rec
            if abs(edge) < c.entry_edge:
                rec.reason = f"sinyal zayıf ({edge:+.3f})"
                return None, rec
            sl, tp = self.levels(sigma_pips)
            long = edge > 0
            entry = ask if long else bid
            sgn = 1 if long else -1
            rec.action = "AL" if long else "SAT"
            rec.entry = round(entry, 5)
            rec.sl_pips, rec.tp_pips = sl, tp
            rec.stop_loss = round(entry - sgn * sl * self.pip, 5)
            rec.take_profit = round(entry + sgn * tp * self.pip, 5)
            rec.valid_until = str(ts + pd.Timedelta(minutes=c.max_hold_min))
            rec.reason = f"P(yukarı) {p_up:.3f}"
            return Intent("OPEN_LONG" if long else "OPEN_SHORT", f"edge {edge:+.3f}",
                          rec.stop_loss, rec.take_profit), rec

        t = open_trade
        held = (ts - t.entry_ts).total_seconds() / 60
        long = t.side == "LONG"
        sgn = 1 if long else -1
        exit_px = bid if long else ask
        pips = (exit_px - t.entry_px) / self.pip * sgn

        # breakeven: kâr al yolunun belli bir kısmı gidildiyse stop'u girişe çek
        if c.breakeven_at and not math.isnan(t.tp_px):
            tp_dist = abs(t.tp_px - t.entry_px) / self.pip
            if pips >= c.breakeven_at * tp_dist and sgn * (t.sl_px - t.entry_px) < 0:
                t.sl_px = t.entry_px

        rec.action = "POZİSYONDA"
        rec.entry, rec.stop_loss, rec.take_profit = t.entry_px, t.sl_px, t.tp_px
        rec.sl_pips = round(abs(t.entry_px - t.sl_px) / self.pip, 1)
        rec.tp_pips = round(abs(t.tp_px - t.entry_px) / self.pip, 1)
        rec.valid_until = str(t.entry_ts + pd.Timedelta(minutes=c.max_hold_min))
        rec.reason = f"{'LONG' if long else 'SHORT'} {pips:+.1f} pip, {held:.0f} dk"

        hit_sl = (exit_px <= t.sl_px) if long else (exit_px >= t.sl_px)
        hit_tp = (exit_px >= t.tp_px) if long else (exit_px <= t.tp_px)
        if hit_sl:
            return Intent("CLOSE", "breakeven stop" if t.sl_px == t.entry_px else "stop"), rec
        if hit_tp:
            return Intent("CLOSE", "kâr al"), rec
        if ts.weekday() == 4 and ts.hour >= c.friday_flat_hour_utc:
            return Intent("CLOSE", "hafta sonu"), rec
        if held >= c.max_hold_min:
            return Intent("CLOSE", "max süre"), rec
        if held >= c.min_hold_min and ((long and edge < -c.exit_edge) or (not long and edge > c.exit_edge)):
            return Intent("CLOSE", "ters sinyal"), rec
        if self.day_blocked(day_pips, pips).startswith("günlük zarar"):
            return Intent("CLOSE", "günlük zarar durdurma"), rec
        return None, rec
