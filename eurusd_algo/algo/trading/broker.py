"""Sanal (paper) broker. Gerçek bir piyasaya ya da hesaba BAĞLANMAZ.

Alış emirleri ask + kayma, satış emirleri bid - kayma fiyatından tam dolar.
Komisyon milyon USD nominal başına sabit ücret olarak düşülür.
"""
from __future__ import annotations

import pandas as pd

from ..config import BrokerConfig
from .ledger import Fill


class PaperBroker:
    def __init__(self, cfg: BrokerConfig, pip: float = 1e-4):
        self.cfg = cfg
        self.pip = pip

    def quote(self, side: str, bid: float, ask: float) -> float:
        slip = self.cfg.slippage_pips * self.pip
        return ask + slip if side == "BUY" else bid - slip

    def execute(self, ts: pd.Timestamp, side: str, qty_eur: float, bid: float, ask: float, reason: str) -> Fill:
        px = self.quote(side, bid, ask)
        fee = abs(qty_eur) * px * self.cfg.commission_per_million_usd / 1e6
        return Fill(ts, side, qty_eur, px, fee, reason)
