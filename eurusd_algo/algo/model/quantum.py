"""Kuantum olasılık matematiği (Kolmogorov dışı, sıraya bağlı).

Klasik olasılıkta P(A ve sonra B) = P(B ve sonra A). Burada piyasanın
"inanç durumu" iki boyutlu karmaşık bir vektördür (qubit). Her olay bu
durumu bir SU(2) dönmesiyle değiştirir. Farklı eksenlerdeki dönmeler
değişmeli değildir (U_A U_B ≠ U_B U_A), bu yüzden olay sırası sonucu
değiştirir; genlikler toplandığı için girişim (interference) terimleri
doğal olarak ortaya çıkar.

Yön ölçümü: P(yukarı) = |<0|ψ>|^2  (Born kuralı).
"""
from __future__ import annotations

import numpy as np

I2 = np.eye(2, dtype=complex)
SX = np.array([[0, 1], [1, 0]], dtype=complex)
SY = np.array([[0, -1j], [1j, 0]], dtype=complex)
SZ = np.array([[1, 0], [0, -1]], dtype=complex)


def axis(theta: np.ndarray, phi: np.ndarray) -> np.ndarray:
    """Küresel açılardan birim eksen (…, 3)."""
    return np.stack([np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], -1)


def su2(angle: np.ndarray, n: np.ndarray) -> np.ndarray:
    """exp(-i angle/2 n·σ). angle: (...), n: (..., 3) -> (..., 2, 2)."""
    c = np.cos(angle / 2)[..., None, None]
    s = np.sin(angle / 2)[..., None, None]
    nsig = n[..., 0, None, None] * SX + n[..., 1, None, None] * SY + n[..., 2, None, None] * SZ
    return c * I2 - 1j * s * nsig


def initial_state(theta0: float, phi0: float, n: int) -> np.ndarray:
    psi = np.array([np.cos(theta0 / 2), np.exp(1j * phi0) * np.sin(theta0 / 2)], dtype=complex)
    return np.broadcast_to(psi, (n, 2)).copy()


def apply_in_order(psi: np.ndarray, U: np.ndarray, order: np.ndarray) -> np.ndarray:
    """psi: (N,2), U: (N,K,2,2), order: (N,K) -> (N,2). Dönmeler order sırasıyla uygulanır."""
    rows = np.arange(len(psi))
    for j in range(order.shape[1]):
        Uj = U[rows, order[:, j]]
        psi = np.einsum("nij,nj->ni", Uj, psi)
    return psi


def born_up(psi: np.ndarray) -> np.ndarray:
    return np.abs(psi[:, 0]) ** 2


def commutator_norm(U1: np.ndarray, U2: np.ndarray) -> float:
    """||[U1,U2]||: 0 ise sıra fark etmez (klasik durum)."""
    return float(np.linalg.norm(U1 @ U2 - U2 @ U1))


# --- Hızlı (reel sayılı) eşdeğer: SU(2) ≅ birim kuaterniyonlar -------------
# exp(-i a/2 n·σ)  ↔  q = (cos a/2, sin a/2 · n). Çarpım Hamilton çarpımıdır,
# yani hâlâ değişmeli DEĞİL (sıra etkisi korunur). Eğitim bu yolu kullanır;
# yukarıdaki karmaşık matris sürümüyle aynı sonucu verir (tests/ içinde kontrol).

def quat(angle: np.ndarray, n: np.ndarray) -> np.ndarray:
    s = np.sin(angle / 2)[..., None]
    return np.concatenate([np.cos(angle / 2)[..., None], s * n], -1)


def quat_mul(q1: np.ndarray, q2: np.ndarray) -> np.ndarray:
    """q1 ∘ q2 (önce q2, sonra q1 uygulanır)."""
    w1, v1 = q1[..., :1], q1[..., 1:]
    w2, v2 = q2[..., :1], q2[..., 1:]
    w = w1 * w2 - np.sum(v1 * v2, -1, keepdims=True)
    v = w1 * v2 + w2 * v1 + np.cross(v1, v2)
    return np.concatenate([w, v], -1)


def rotate(qt: np.ndarray, r: np.ndarray) -> np.ndarray:
    """Bloch vektörü r'yi kuaterniyonla döndür."""
    w, v = qt[..., :1], qt[..., 1:]
    t = 2 * np.cross(v, r)
    return r + w * t + np.cross(v, t)


def bloch(theta0: float, phi0: float) -> np.ndarray:
    return np.array([np.sin(theta0) * np.cos(phi0), np.sin(theta0) * np.sin(phi0), np.cos(theta0)])
