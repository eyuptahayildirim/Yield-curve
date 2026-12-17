"""Klasik karşılaştırma modelleri.

- LogisticBaseline: lojistik regresyon, olayların sırasını görmez.
- OrderAwareLogistic: aynı özellikler + olay sırası bilgisi (her çift için
  "hangisi önce" ve bunun özelliklerle etkileşimi). Hâlâ klasik olasılık.

Üç model yan yana okunur:
  kuantum ≈ lojistik          → ek karmaşıklık bir şey katmıyor
  sıralı lojistik > lojistik  → sıra bilgisi değerli (ama bu tek başına "kuantum" değil)
  kuantum > sıralı lojistik   → sıra etkisinin kuantum yapısı klasik modelden iyi açıklıyor
"""
from __future__ import annotations

import numpy as np

from ..features import precedence


class LogisticBaseline:
    def __init__(self, l2: float = 1e-3):
        self.l2 = l2
        self.w = None

    def _design(self, X, order=None):
        return np.column_stack([np.ones(len(X)), X])

    def fit(self, X: np.ndarray, y: np.ndarray, order: np.ndarray | None = None,
            epochs: int = 500, lr: float = 0.1) -> "LogisticBaseline":
        A = self._design(X, order)
        self.mu = A[:, 1:].mean(0)
        self.sd = A[:, 1:].std(0) + 1e-9
        A = self._scale(A)
        self.w = np.zeros(A.shape[1])
        for _ in range(epochs):
            p = 1 / (1 + np.exp(-A @ self.w))
            grad = A.T @ (p - y) / len(y) + self.l2 * np.r_[0.0, self.w[1:]]
            self.w -= lr * grad
        return self

    def _scale(self, A):
        A = A.copy()
        A[:, 1:] = (A[:, 1:] - self.mu) / self.sd
        return A

    def predict_proba(self, X: np.ndarray, order=None) -> np.ndarray:
        A = self._scale(self._design(X, order))
        return np.clip(1 / (1 + np.exp(-A @ self.w)), 1e-6, 1 - 1e-6)


class OrderAwareLogistic(LogisticBaseline):
    def _design(self, X, order=None):
        prec = precedence(order)
        k = X.shape[1]
        inter = np.column_stack([X[:, i] * X[:, j] for i in range(k) for j in range(i + 1, k)])
        return np.column_stack([np.ones(len(X)), X, prec, inter * prec])
