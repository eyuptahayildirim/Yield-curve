"""Klasik karşılaştırma modeli: lojistik regresyon (sıradan bağımsız).

Kuantum modelin gerçekten bir şey kattığını görmek için aynı özelliklerle
eğitilir ve aynı metriklerle raporlanır.
"""
from __future__ import annotations

import numpy as np


class LogisticBaseline:
    def __init__(self, l2: float = 1e-3):
        self.l2 = l2
        self.w = None

    def _design(self, X):
        return np.column_stack([np.ones(len(X)), X])

    def fit(self, X: np.ndarray, y: np.ndarray, epochs: int = 500, lr: float = 0.1) -> "LogisticBaseline":
        A = self._design(X)
        self.w = np.zeros(A.shape[1])
        for _ in range(epochs):
            p = 1 / (1 + np.exp(-A @ self.w))
            grad = A.T @ (p - y) / len(y) + self.l2 * self.w
            self.w -= lr * grad
        return self

    def predict_proba(self, X: np.ndarray, order=None) -> np.ndarray:
        return np.clip(1 / (1 + np.exp(-self._design(X) @ self.w)), 1e-6, 1 - 1e-6)
