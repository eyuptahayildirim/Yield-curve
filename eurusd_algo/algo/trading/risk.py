"""Risk kontrolleri: her emir sanal broker'a gitmeden önce buradan geçer.

- İşlem büyüklüğü: trade_size_eur (varsayılan 1.000.000 EUR, 1 pip = 100 USD)
- Anlık pozisyon limiti: |pozisyon| ≤ max_position_eur
- Günlük işlem hacmi limiti: o gün yapılan alış+satış nominal toplamı ≤ daily_volume_limit_usd
(Günlük kâr hedefi ve günlük zarar durdurma strateji tarafında, pip cinsinden.)
"""
from __future__ import annotations

import pandas as pd

from ..config import RiskConfig
from .ledger import Ledger


class RiskManager:
    def __init__(self, cfg: RiskConfig):
        self.cfg = cfg
        self.rejections: list[tuple] = []

    def entry_size(self, price: float | None = None) -> float:
        return float(min(self.cfg.trade_size_eur, self.cfg.max_position_eur))

    def check(self, ts: pd.Timestamp, ledger: Ledger, side: str, qty_eur: float, price: float,
              is_close: bool, mid: float) -> tuple[bool, str]:
        day = ledger.day(ts)
        notional = qty_eur * price
        if not is_close:
            new_pos = ledger.position_eur + (qty_eur if side == "BUY" else -qty_eur)
            if abs(new_pos) > self.cfg.max_position_eur + 1e-6:
                return self._reject(ts, "pozisyon limiti")
        if day.volume_usd + notional > self.cfg.daily_volume_limit_usd:
            if not (is_close and self.cfg.allow_close_over_volume):
                return self._reject(ts, "günlük hacim limiti")
        return True, ""

    def _reject(self, ts, reason):
        self.rejections.append((ts, reason))
        return False, reason
