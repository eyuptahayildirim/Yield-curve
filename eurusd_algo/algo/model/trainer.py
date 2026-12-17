"""Model eğitimi ve değerlendirme.

scipy gerektirmemek için Adam optimizasyonu + merkezi sayısal türev
kullanılır (parametre sayısı ~22, bu yeterince hızlı).
Ayrım kronolojiktir: geleceği görerek eğitim yapılmaz.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import ModelConfig
from ..features import model_inputs
from .baseline import LogisticBaseline, OrderAwareLogistic
from .qq import qq_test
from .qcog import QCogModel


def log_loss(y, p):
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def auc(y, p):
    r = pd.Series(p).rank().to_numpy()
    n1 = y.sum()
    n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else float("nan")


def evaluate(model, X, order, y, fwd_ret, edge: float = 0.04) -> dict:
    p = model.predict_proba(X, order)
    sig = np.abs(p - 0.5) > edge
    hit = ((p > 0.5) == (y == 1))
    signed = np.sign(p - 0.5) * fwd_ret
    return {
        "n": int(len(y)),
        "accuracy": float(hit.mean()),
        "log_loss": log_loss(y, p),
        "brier": float(np.mean((p - y) ** 2)),
        "auc": auc(y, p),
        "signal_share": float(sig.mean()),
        "hit_rate_on_signal": float(hit[sig].mean()) if sig.any() else float("nan"),
        "avg_bps_on_signal": float(signed[sig].mean() * 1e4) if sig.any() else float("nan"),
    }


def split(f: pd.DataFrame, frac: float):
    d = f.dropna(subset=["y"])
    cut = int(len(d) * frac)
    return d.iloc[:cut], d.iloc[cut:]


def fit_qcog(train: pd.DataFrame, cfg: ModelConfig, log=print) -> QCogModel:
    X, order = model_inputs(train)
    y = train["y"].to_numpy()
    model = QCogModel(X.shape[1], seed=cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    p = model.params.copy()
    m = np.zeros_like(p)
    v = np.zeros_like(p)
    b1, b2 = 0.9, 0.999

    def loss(params, idx):
        return log_loss(y[idx], model.predict_proba(X[idx], order[idx], params)) + cfg.l2 * np.sum(params[2:] ** 2)

    for t in range(1, cfg.epochs + 1):
        idx = rng.choice(len(y), size=min(cfg.batch_size, len(y)), replace=False)
        g = np.zeros_like(p)
        for i in range(len(p)):
            e = np.zeros_like(p)
            e[i] = cfg.fd_eps
            g[i] = (loss(p + e, idx) - loss(p - e, idx)) / (2 * cfg.fd_eps)
        m = b1 * m + (1 - b1) * g
        v = b2 * v + (1 - b2) * g ** 2
        p -= cfg.learning_rate * (m / (1 - b1 ** t)) / (np.sqrt(v / (1 - b2 ** t)) + 1e-8)
        if t % 50 == 0 or t == 1:
            log(f"  epoch {t:4d}  loss {loss(p, idx):.5f}")
    model.params = p
    return model


def train_and_report(f: pd.DataFrame, cfg: ModelConfig, edge: float, log=print,
                     qq_lookback: int = 120) -> tuple[QCogModel, dict]:
    tr, te = split(f, cfg.train_fraction)
    log(f"Eğitim: {len(tr)} bar ({tr.index[0]} → {tr.index[-1]}), test: {len(te)} bar")
    model = fit_qcog(tr, cfg, log)
    Xtr, otr = model_inputs(tr)
    base = LogisticBaseline(cfg.l2).fit(Xtr, tr["y"].to_numpy())
    base_ord = OrderAwareLogistic(cfg.l2).fit(Xtr, tr["y"].to_numpy(), otr)

    report = {}
    for name, d in (("train", tr), ("test", te)):
        X, o = model_inputs(d)
        y, r = d["y"].to_numpy(), d["fwd_ret"].to_numpy()
        report[name] = {"qcog": evaluate(model, X, o, y, r, edge),
                        "logistic": evaluate(base, X, o, y, r, edge),
                        "logistic_order": evaluate(base_ord, X, o, y, r, edge),
                        "base_rate_up": float(y.mean())}
    Xte, ote = model_inputs(te)
    report["order_diagnostics"] = model.order_effect(Xte[:5000], ote[:5000])
    report["qq_test"] = qq_test(f, qq_lookback)   # sadece olay yönlerini kullanır, etiketi değil
    report["train_period"] = [str(tr.index[0]), str(tr.index[-1])]
    report["test_period"] = [str(te.index[0]), str(te.index[-1])]
    return model, report
