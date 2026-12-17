"""Hesap defteri: pozisyon, nakit, gerçekleşen/gerçekleşmeyen K/Z, günlük sayaçlar."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class Fill:
    ts: pd.Timestamp
    side: str          # "BUY" / "SELL"
    qty_eur: float
    price: float
    fee_usd: float
    reason: str

    @property
    def notional_usd(self) -> float:
        return abs(self.qty_eur) * self.price


@dataclass
class Trade:
    """Açılıştan kapanışa tam bir işlem (round-trip)."""
    side: str
    qty_eur: float
    entry_ts: pd.Timestamp
    entry_px: float
    exit_ts: pd.Timestamp | None = None
    exit_px: float | None = None
    fees_usd: float = 0.0
    p_up_entry: float = float("nan")
    exit_reason: str = ""
    sl_px: float = float("nan")      # stop fiyatı (girişte belirlenir, breakeven'da girişe çekilir)
    tp_px: float = float("nan")      # kâr al fiyatı

    @property
    def pnl_usd(self) -> float:
        if self.exit_px is None:
            return 0.0
        sign = 1 if self.side == "LONG" else -1
        return sign * self.qty_eur * (self.exit_px - self.entry_px) - self.fees_usd

    @property
    def pips(self) -> float:
        if self.exit_px is None:
            return 0.0
        sign = 1 if self.side == "LONG" else -1
        return sign * (self.exit_px - self.entry_px) / 1e-4

    @property
    def minutes(self) -> float:
        return (self.exit_ts - self.entry_ts).total_seconds() / 60 if self.exit_ts is not None else 0.0


@dataclass
class DayStats:
    volume_usd: float = 0.0
    realized_usd: float = 0.0
    realized_pips: float = 0.0
    trades: int = 0


@dataclass
class Ledger:
    cash_usd: float
    position_eur: float = 0.0
    open_trade: Trade | None = None
    trades: list[Trade] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    days: dict = field(default_factory=dict)
    equity: list[tuple] = field(default_factory=list)   # (ts, equity, position_eur, mid)
    last_close_ts: pd.Timestamp | None = None
    start_cash: float = 0.0

    def __post_init__(self):
        self.start_cash = self.cash_usd

    def day(self, ts: pd.Timestamp) -> DayStats:
        return self.days.setdefault(ts.date(), DayStats())

    def apply_fill(self, f: Fill, p_up: float = float("nan"), sl_px: float = float("nan"),
                   tp_px: float = float("nan")) -> None:
        signed = f.qty_eur if f.side == "BUY" else -f.qty_eur
        self.cash_usd -= signed * f.price + f.fee_usd
        d = self.day(f.ts)
        d.volume_usd += f.notional_usd
        self.fills.append(f)

        if self.open_trade is None:
            self.open_trade = Trade("LONG" if f.side == "BUY" else "SHORT", f.qty_eur, f.ts, f.price,
                                    fees_usd=f.fee_usd, p_up_entry=p_up, sl_px=sl_px, tp_px=tp_px)
        else:
            t = self.open_trade
            t.exit_ts, t.exit_px, t.exit_reason = f.ts, f.price, f.reason
            t.fees_usd += f.fee_usd
            d.realized_usd += t.pnl_usd
            d.realized_pips += t.pips
            d.trades += 1
            self.trades.append(t)
            self.open_trade = None
            self.last_close_ts = f.ts
        self.position_eur += signed

    def mark(self, ts: pd.Timestamp, mid: float) -> float:
        eq = self.cash_usd + self.position_eur * mid
        self.equity.append((ts, eq, self.position_eur, mid))
        return eq

    def unrealized_pips(self, mid: float) -> float:
        t = self.open_trade
        if t is None:
            return 0.0
        return (1 if t.side == "LONG" else -1) * (mid - t.entry_px) / 1e-4

    def unrealized_usd(self, mid: float) -> float:
        t = self.open_trade
        if t is None:
            return 0.0
        sign = 1 if t.side == "LONG" else -1
        return sign * t.qty_eur * (mid - t.entry_px) - t.fees_usd

    # --- tablolar
    def trades_df(self) -> pd.DataFrame:
        rows = [{"side": t.side, "qty_eur": t.qty_eur, "entry_ts": t.entry_ts, "entry_px": t.entry_px,
                 "exit_ts": t.exit_ts, "exit_px": t.exit_px, "minutes": round(t.minutes, 1),
                 "pips": round(t.pips, 2), "fees_usd": round(t.fees_usd, 4), "pnl_usd": round(t.pnl_usd, 4),
                 "p_up_entry": round(t.p_up_entry, 4), "sl_px": round(t.sl_px, 5), "tp_px": round(t.tp_px, 5),
                 "exit_reason": t.exit_reason} for t in self.trades]
        return pd.DataFrame(rows)

    def daily_df(self) -> pd.DataFrame:
        rows = [{"date": str(k), "realized_usd": round(v.realized_usd, 2), "pips": round(v.realized_pips, 1),
                 "trades": v.trades,
                 "volume_usd": round(v.volume_usd, 2)} for k, v in sorted(self.days.items()) if v.volume_usd > 0]
        return pd.DataFrame(rows)

    def equity_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.equity, columns=["ts", "equity_usd", "position_eur", "mid"]).set_index("ts")
