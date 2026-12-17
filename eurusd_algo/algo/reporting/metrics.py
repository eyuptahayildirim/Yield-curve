"""P&L özet metrikleri."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import Config
from ..trading.ledger import Ledger


def summary(ledger: Ledger, cfg: Config, last_ts=None, last_mid=None) -> dict:
    tr = ledger.trades_df()
    eq = ledger.equity_df()
    daily = ledger.daily_df()
    pnl = tr["pnl_usd"] if len(tr) else pd.Series(dtype=float)

    total = (eq["equity_usd"].iloc[-1] - ledger.start_cash) if len(eq) else 0.0
    dd = (eq["equity_usd"] - eq["equity_usd"].cummax()).min() if len(eq) else 0.0
    day_eq = eq["equity_usd"].resample("1D").last().dropna() if len(eq) else pd.Series(dtype=float)
    day_ret = day_eq.diff().dropna()
    sharpe = float(day_ret.mean() / day_ret.std() * np.sqrt(252)) if len(day_ret) > 2 and day_ret.std() > 0 else float("nan")
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    today = ledger.day(last_ts) if last_ts is not None else None

    return {
        "as_of": str(last_ts) if last_ts is not None else "",
        "last_mid": last_mid,
        "total_pnl_usd": float(total),
        "realized_pnl_usd": float(pnl.sum()) if len(pnl) else 0.0,
        "unrealized_pnl_usd": float(ledger.unrealized_usd(last_mid)) if last_mid else 0.0,
        "today_realized_usd": float(today.realized_usd) if today else 0.0,
        "today_pips": float(today.realized_pips) if today else 0.0,
        "open_pips": float(ledger.unrealized_pips(last_mid)) if last_mid else 0.0,
        "total_pips": float(tr["pips"].sum()) if len(tr) else 0.0,
        "daily_target_pips": cfg.strategy.daily_target_pips,
        "daily_stop_pips": cfg.strategy.daily_stop_pips,
        "days_target_hit": int((daily["pips"] >= cfg.strategy.daily_target_pips).sum()) if len(daily) else 0,
        "avg_daily_pips": float(daily["pips"].mean()) if len(daily) else float("nan"),
        "trade_size_eur": cfg.risk.trade_size_eur,
        "today_volume_usd": float(today.volume_usd) if today else 0.0,
        "daily_volume_limit_usd": cfg.risk.daily_volume_limit_usd,
        "max_position_eur": cfg.risk.max_position_eur,
        "trades": int(len(tr)),
        "win_rate": float((pnl > 0).mean()) if len(pnl) else float("nan"),
        "avg_pips": float(tr["pips"].mean()) if len(tr) else float("nan"),
        "avg_hold_min": float(tr["minutes"].mean()) if len(tr) else float("nan"),
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else float("nan"),
        "max_drawdown_usd": float(dd),
        "sharpe_daily_ann": sharpe,
        "fees_usd": float(tr["fees_usd"].sum()) if len(tr) else 0.0,
        "days": int(len(daily)),
        "open_position": None if ledger.open_trade is None else {
            "side": ledger.open_trade.side, "qty_eur": ledger.open_trade.qty_eur,
            "entry_ts": str(ledger.open_trade.entry_ts), "entry_px": ledger.open_trade.entry_px,
            "sl_px": ledger.open_trade.sl_px, "tp_px": ledger.open_trade.tp_px},
    }
