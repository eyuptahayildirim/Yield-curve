"""Eğri belirsizliği ("elektron bulutu").

Fiyatlama eğrisi cezalı en küçük kareler ile tahmin ediliyor; cezalar bir önsel (prior)
gibi davrandığı için çözüm bir MAP tahminidir. Çözüm etrafındaki Laplace yaklaşımı:

    Cov(θ) ≈ σ² (JᵀJ)⁻¹

J: ağırlıklı artıkların (veri + ceza satırları) Jacobian'ı, σ²: veri satırlarından,
etkin serbestlik derecesiyle (şapka matrisinin izi) tahmin edilen gürültü varyansı.
Bu kovaryanstan eğri örnekleri çekilerek her vadede dağılım elde edilir:
  * veri yoğun / gösterge olan vadelerde bulut dar,
  * veri boşluklarında, uzun uçta ve veriyle desteklenmeyen PPK basamaklarında geniş.

Not: Bu "bugünkü eğriyi ne kadar iyi biliyoruz" belirsizliğidir (tahmin belirsizliği),
"yarın faizler nerede olacak" belirsizliği değildir.
"""
from __future__ import annotations

import numpy as np

from .curves import FitResult, PricingCurveFitter
from .data import Snapshot


def posterior_cov(fit: FitResult) -> tuple[np.ndarray, float, float]:
    J, r, nd = fit.jac, fit.fun, fit.n_data
    if J is None:
        raise ValueError("FitResult Jacobian içermiyor")
    JTJ = J.T @ J
    JTJ_inv = np.linalg.pinv(JTJ)
    Jd = J[:nd]
    p_eff = float(np.trace(Jd @ JTJ_inv @ Jd.T))
    s2 = float(np.sum(r[:nd] ** 2) / max(nd - p_eff, 1.0))
    return s2 * JTJ_inv, s2, p_eff


def sample_curves(fitter: PricingCurveFitter, snap: Snapshot, fit: FitResult, n: int = 400, seed: int = 0):
    bounds, knots = fitter.layout(snap)
    cov, s2, p_eff = posterior_cov(fit)
    rng = np.random.default_rng(seed)
    X = rng.multivariate_normal(fit.params, cov, size=n, method="eigh")
    curves = [fitter._unpack(x, bounds, knots, snap.anchor_cont) for x in X]
    return curves, {"sigma_bp": np.sqrt(s2), "p_eff": p_eff, "n_data": fit.n_data, "n_par": len(fit.params)}


def bands(curves, tenors: np.ndarray, kind: str = "zero") -> dict:
    """kind: 'zero' (yıllık bileşik %), 'fwd' (gecelik basit %)"""
    if kind == "zero":
        M = np.array([c.zero_annual(tenors) for c in curves]) * 100
    else:
        M = np.array([100 * 365 * np.expm1(c.fwd(tenors) / 365) for c in curves])
    q = np.percentile(M, [5, 25, 50, 75, 95], axis=0)
    return {"samples": M, "p05": q[0], "p25": q[1], "p50": q[2], "p75": q[3], "p95": q[4],
            "std_bp": M.std(axis=0) * 100}


def bond_yield_bands(curves, snap: Snapshot) -> np.ndarray:
    """Her seri için model getirisi dağılımının standart sapması (bp)."""
    from .bonds import model_yields

    Y = np.array([model_yields(snap.block, snap.block.price(c.df), snap.y_mid) for c in curves])
    return Y.std(axis=0) * 1e4
