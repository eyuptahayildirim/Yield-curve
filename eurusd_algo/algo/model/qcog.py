"""Ana model: kuantum-biliş (quantum cognition) yön modeli.

Parametreler:
  theta0, phi0           başlangıç inanç durumu
  her özellik k için:
    a_k, b_k             dönme açısı = a_k * z_k + b_k
    Θ_k, Φ_k             dönme ekseni (küresel açılar)

Tahmin: durum, olaylar eskiden yeniye sırayla uygulanarak döndürülür,
sonra "yukarı" yönünde ölçülür. Aynı özellik değerleri farklı sırayla
gelirse farklı olasılık çıkar; bu modelin klasik olmayan kısmıdır.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..features import FEATURES
from . import quantum as q

EPS = 1e-6


class QCogModel:
    def __init__(self, n_features: int = len(FEATURES), params: np.ndarray | None = None, seed: int = 0):
        self.k = n_features
        if params is None:
            rng = np.random.default_rng(seed)
            per = np.column_stack([
                rng.normal(0, 0.1, n_features),          # a
                np.zeros(n_features),                    # b
                rng.uniform(0.3, np.pi - 0.3, n_features),  # Θ
                rng.uniform(0, 2 * np.pi, n_features),   # Φ
            ])
            params = np.concatenate([[np.pi / 2, 0.0], per.ravel()])
        self.params = np.asarray(params, dtype=float)

    # --- parametre açma
    def _unpack(self, p: np.ndarray):
        per = p[2:].reshape(self.k, 4)
        return p[0], p[1], per[:, 0], per[:, 1], per[:, 2], per[:, 3]

    def unitaries(self, X: np.ndarray, p: np.ndarray | None = None) -> np.ndarray:
        p = self.params if p is None else p
        _, _, a, b, th, ph = self._unpack(p)
        angles = X * a + b                                # (N,K)
        n = np.broadcast_to(q.axis(th, ph), (len(X), self.k, 3))
        return q.su2(angles, n)                           # (N,K,2,2)

    def predict_proba(self, X: np.ndarray, order: np.ndarray, p: np.ndarray | None = None) -> np.ndarray:
        """P(yukarı) = (1 + z)/2; z, Bloch vektörünün olaylar sırayla uygulandıktan sonraki z bileşeni."""
        p = self.params if p is None else p
        th0, ph0, a, b, th, ph = self._unpack(p)
        Q = q.quat(X * a + b, np.broadcast_to(q.axis(th, ph), (len(X), self.k, 3)))  # (N,K,4)
        rows = np.arange(len(X))
        tot = Q[rows, order[:, 0]]
        for j in range(1, self.k):
            tot = q.quat_mul(Q[rows, order[:, j]], tot)
        r = q.rotate(tot, np.broadcast_to(q.bloch(th0, ph0), (len(X), 3)))
        return np.clip((1 + r[:, 2]) / 2, EPS, 1 - EPS)

    def predict_proba_matrix(self, X: np.ndarray, order: np.ndarray) -> np.ndarray:
        """Aynı hesap, karmaşık 2x2 matrislerle (yavaş; doğrulama için)."""
        th0, ph0 = self.params[0], self.params[1]
        psi = q.initial_state(th0, ph0, len(X))
        psi = q.apply_in_order(psi, self.unitaries(X), order)
        return np.clip(q.born_up(psi), EPS, 1 - EPS)

    # --- teşhis: sıranın etkisi ne kadar?
    def order_effect(self, X: np.ndarray, order: np.ndarray) -> dict:
        p_fwd = self.predict_proba(X, order)
        p_rev = self.predict_proba(X, order[:, ::-1])
        rng = np.random.default_rng(0)
        perms = [rng.permuted(np.tile(np.arange(self.k), (len(X), 1)), axis=1) for _ in range(12)]
        p_mix = np.mean([self.predict_proba(X, o) for o in perms], axis=0)  # sıradan bağımsız "klasik" ortalama
        U = self.unitaries(np.ones((1, self.k)))[0]
        comm = {f"{FEATURES[i]}|{FEATURES[j]}": q.commutator_norm(U[i], U[j])
                for i in range(self.k) for j in range(i + 1, self.k)}
        return {
            "mean_abs_order_effect": float(np.mean(np.abs(p_fwd - p_rev))),
            "mean_abs_interference": float(np.mean(np.abs(p_fwd - p_mix))),
            "commutators": comm,
        }

    # --- kaydet / yükle
    def save(self, path: str, meta: dict | None = None) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"k": self.k, "features": FEATURES,
                                          "params": self.params.tolist(), "meta": meta or {}}, indent=2))

    @classmethod
    def load(cls, path: str) -> "QCogModel":
        d = json.loads(Path(path).read_text())
        return cls(d["k"], np.array(d["params"]))
