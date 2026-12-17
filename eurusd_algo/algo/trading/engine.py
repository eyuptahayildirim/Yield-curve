"""Olay döngüsü: veri akışı → model olasılığı → strateji (öneri) → risk → sanal broker → defter.

Akış kaynağı soyuttur: `ReplayFeed` geçmiş veriyi (istenirse gerçek zamanlı hızda) oynatır,
`algo/live.py` canlı Bloomberg verisini aynı arayüzle (ts, bid, ask, mid, p_up, sigma_pips) besler.
"""
from __future__ import annotations

import math
import time
from typing import Callable, Iterator

import pandas as pd

from ..config import Config
from .broker import PaperBroker
from .ledger import Ledger
from .risk import RiskManager
from .strategy import HoldingStrategy, Recommendation


class ReplayFeed:
    def __init__(self, bars: pd.DataFrame, speed: float = 0.0):
        """speed=0 en hızlı; speed=60 → 1 dk'lık bar 1 saniyede oynar."""
        self.bars = bars
        self.speed = speed

    def __iter__(self) -> Iterator[tuple]:
        prev = None
        b = self.bars
        sig = b["sigma_pips"] if "sigma_pips" in b.columns else pd.Series(float("nan"), index=b.index)
        for ts, bid, ask, mid, p, s in zip(b.index, b["bid"], b["ask"], b["mid"], b["p_up"], sig):
            if self.speed and prev is not None:
                time.sleep(min((ts - prev).total_seconds() / self.speed, 5.0))
            prev = ts
            yield ts, bid, ask, mid, p, s


class PaperEngine:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ledger = Ledger(cfg.broker.starting_cash_usd)
        self.broker = PaperBroker(cfg.broker, cfg.data.pip)
        self.risk = RiskManager(cfg.risk)
        self.strategy = HoldingStrategy(cfg.strategy, cfg.data.pip, cfg.features.horizon)
        self.recommendation: Recommendation | None = None
        self.signals: list[dict] = []     # verilen AL/SAT önerileri (gerçekleşsin ya da reddedilsin)

    def step(self, ts, bid, ask, mid, p_up, sigma_pips=float("nan")) -> None:
        L = self.ledger
        if p_up is None or (isinstance(p_up, float) and math.isnan(p_up)):
            L.mark(ts, mid)
            return
        day = L.day(ts)
        intent, rec = self.strategy.decide(ts, p_up, bid, ask, L.open_trade, L.last_close_ts, sigma_pips,
                                           day.realized_pips, day.trades)
        self.recommendation = rec
        if intent is not None:
            if intent.action == "CLOSE":
                side = "SELL" if L.open_trade.side == "LONG" else "BUY"
                qty = L.open_trade.qty_eur
                is_close = True
            else:
                side = "BUY" if intent.action == "OPEN_LONG" else "SELL"
                qty = self.risk.entry_size()
                is_close = False
            px = self.broker.quote(side, bid, ask)
            ok, why = self.risk.check(ts, L, side, qty, px, is_close, mid)
            if not is_close:
                self.signals.append({**rec.to_dict(), "executed": bool(ok and qty > 0), "rejected": why})
            if ok and qty > 0:
                L.apply_fill(self.broker.execute(ts, side, qty, bid, ask, intent.reason), p_up,
                             intent.sl_px, intent.tp_px)
                if not is_close:   # gerçek dolum fiyatına göre stop/kâr al'ı kaydır (kayma dahil)
                    t = L.open_trade
                    shift = t.entry_px - rec.entry
                    t.sl_px, t.tp_px = round(t.sl_px + shift, 5), round(t.tp_px + shift, 5)
        L.mark(ts, mid)

    def check_stops(self, ts, bid, ask) -> str | None:
        """Canlıda her kotasyonda: açık pozisyonun stop'u ya da kâr al'ı dakika dolmadan değdiyse hemen kapat."""
        t = self.ledger.open_trade
        if t is None or math.isnan(t.sl_px) or math.isnan(t.tp_px):
            return None
        long = t.side == "LONG"
        px = bid if long else ask               # kapanışta kullanılacak fiyat
        reason = None
        if (long and px <= t.sl_px) or (not long and px >= t.sl_px):
            reason = "breakeven stop" if t.sl_px == t.entry_px else "stop"
        elif (long and px >= t.tp_px) or (not long and px <= t.tp_px):
            reason = "kâr al"
        if reason:
            side = "SELL" if long else "BUY"
            self.ledger.apply_fill(self.broker.execute(ts, side, t.qty_eur, bid, ask, reason))
        return reason

    def run(self, feed, on_progress: Callable[["PaperEngine", object], None] | None = None,
            every: int = 1440) -> Ledger:
        last = None
        for i, (ts, bid, ask, mid, p_up, sigma) in enumerate(feed):
            self.step(ts, bid, ask, mid, p_up, sigma)
            last = (ts, mid)
            if on_progress and i % every == 0:
                on_progress(self, last)
        if on_progress and last:
            on_progress(self, last)
        return self.ledger
