"""Dinamik eğri bulutu: Kalman filtresi (yinelemeli EKF).

Durum vektörü  x = [θ, μ, d]
    θ : fiyatlama eğrisinin parametreleri (PPK basamak forward'ları + düğüm forward'ları)
    μ : her serinin kalıcı spread'i (kıtlık, likidite, vergi müşteri etkisi...) — yavaş rastgele yürüyüş
    d : her serinin geçici sapması — AR(1), ortalamaya döner  ->  rich/cheap sinyalinin modeldeki karşılığı

Ölçüm (kotasyonu olan her seri i için)
    y_i = Y_i(θ) + μ_i + d_i + ε_i ,   ε_i ~ N(0, r_i²),   r_i = max(makas/2, taban)
Sözde ölçüm (her gösterge b için):  μ_b + d_b = 0 ± kf_bench_sd_bp   -> eğri göstergelerden geçer
Sözde ölçüm (TLREF):  ilk segment = TLREF ± kf_anchor_sd_bp (zayıf; kısa bonolar baz gösterirse veri kazanır)
Sözde ölçüm (basamaklar):  ardışık PPK basamak farkı 0 ± kf_step_sd_bp, farkların farkı 0 ± kf_step2_sd_bp
                           (indir-artır-indir zikzağını engeller; statik eğrideki cezaların karşılığı)

Geçiş (bir günden ötekine)
    θ_bugün = A θ_dün + η     A: takvim tutarlı eşleme (aynı takvim gününün forward'u değişmez
                                 kabul edilir; PPK basamakları takvim tarihine bağlı)
    η ~ N(0, Q),  Q = q² · iş_günü · C   (C: vadeler arası korelasyon, exp(-|Δτ|/ℓ))
    PPK karar gününde ön uca ek sıçrama varyansı (bulut toplantıdan önce geniş, sonra daralır)
    μ_bugün = μ_dün + ν,  ν ~ N(0, q_μ²·iş_günü)
    d_bugün = φ^iş_günü · d_dün + ω,  φ = 2^(-1/yarı_ömür), durağan sd = kf_dev_sd_bp
    TCMB alımı olan seride μ ve d'ye ek sıçrama varyansı; REJIM olayında μ'ye ek varyans
    Yeni ihraç edilen seri: μ ~ N(0, kf_spread_init_bp²), d ~ N(0, kf_dev_sd_bp²)

Çıktılar her gün: eğri + kovaryans, seri bazında adil getiri ve 1σ (eğri / spread / toplam),
bir-gün-önceden tahmin hataları (inovasyon) ve bir-dışarıda (LOO) hataları.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .bonds import model_yields
from .config import Config
from .curves import PricingCurve, PricingCurveFitter
from .data import Snapshot


@dataclass
class KFState:
    date: pd.Timestamp
    settle: pd.Timestamp
    bounds: np.ndarray
    knots: np.ndarray
    anchor: float | None
    theta: np.ndarray
    isins: list
    s: np.ndarray  # [μ (m), d (m)]
    P: np.ndarray
    curve: PricingCurve

    @property
    def p(self) -> int:
        return len(self.theta)


@dataclass
class KFDay:
    state: KFState
    isins: list  # snapshot sırası
    y_curve: np.ndarray  # sadece eğri
    y_fair: np.ndarray  # eğri + spread
    spread_bp: np.ndarray  # μ + d
    perm_bp: np.ndarray  # μ (kalıcı)
    dev_bp: np.ndarray  # d (geçici sapma)
    dev_sd_bp: np.ndarray  # d'nin sonsal sd'si
    sd_curve_bp: np.ndarray
    sd_spread_bp: np.ndarray
    sd_fair_bp: np.ndarray
    innov_bp: np.ndarray  # piyasa - dünkü bilgiyle tahmin (güncelleme öncesi)
    innov_sd_bp: np.ndarray
    loo_bp: np.ndarray  # piyasa - (bu gözlem hariç) tahmin
    loo_sd_bp: np.ndarray
    observed: np.ndarray


def _anc(snap):
    """Kalman'ın TLREF sözde ölçümü: pipeline doldurduysa TLREF + son ölçülen kısa uç bazı."""
    a = getattr(snap, "anchor_fit", None)
    return a if a is not None else snap.anchor_cont


class KalmanCurve:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.fitter = PricingCurveFitter(cfg)

    # ------------------------------------------------------------------ yapı
    def _locations(self, bounds: np.ndarray, knots: np.ndarray, anchor) -> np.ndarray:
        K = len(bounds) - 1
        steps = 0.5 * (bounds[:-1] + bounds[1:]) if K > 0 else np.array([])
        return np.concatenate([steps, knots])

    def _prior_rows(self, bounds, anchor, p):
        """TLREF ve basamak düzgünlüğü sözde gözlemleri: (H satırları, z, R) — θ'da doğrusal."""
        cfg = self.cfg
        K = len(bounds) - 1
        rows, z, r = [], [], []
        if K > 0 and anchor is not None and getattr(cfg, "kf_anchor_sd_bp", 0) > 0:
            h = np.zeros(p)
            h[0] = 1.0
            rows.append(h), z.append(anchor), r.append((cfg.kf_anchor_sd_bp / 1e4) ** 2)
        if K > 0:
            path = np.arange(K + 1)  # basamaklar + eğriye geçiş (ilk düğüm)
            for j in range(K):
                h = np.zeros(p)
                h[path[j + 1]], h[path[j]] = 1.0, -1.0
                rows.append(h), z.append(0.0), r.append((cfg.kf_step_sd_bp / 1e4) ** 2)
            for j in range(K - 1):
                h = np.zeros(p)
                h[path[j + 2]], h[path[j + 1]], h[path[j]] = 1.0, -2.0, 1.0
                rows.append(h), z.append(0.0), r.append((cfg.kf_step2_sd_bp / 1e4) ** 2)
        if not rows:
            return np.zeros((0, p)), np.zeros(0), np.zeros(0)
        return np.array(rows), np.array(z), np.array(r)

    def _corr(self, loc: np.ndarray) -> np.ndarray:
        return np.exp(-np.abs(loc[:, None] - loc[None, :]) / self.cfg.kf_corr_len_years)

    def _curve(self, theta, bounds, knots, anchor) -> PricingCurve:
        return self.fitter._unpack(theta, bounds, knots, anchor)

    def _yields(self, snap: Snapshot, curve) -> np.ndarray:
        return model_yields(snap.block, snap.block.price(curve.df), snap.y_mid)

    def _jac_theta(self, snap, theta, bounds, knots, anchor, y0, h=1e-5) -> np.ndarray:
        J = np.empty((snap.block.n, len(theta)))
        for k in range(len(theta)):
            th = theta.copy()
            th[k] += h
            J[:, k] = (self._yields(snap, self._curve(th, bounds, knots, anchor)) - y0) / h
        return J

    # ------------------------------------------------------------------ başlangıç
    def init(self, snap: Snapshot, static_fit) -> KFState:
        cfg = self.cfg
        bounds, knots = self.fitter.layout(snap)
        loc = self._locations(bounds, knots, _anc(snap))
        theta = np.asarray(static_fit.params, dtype=float).copy()
        if len(theta) != len(loc):
            raise ValueError("Kalman başlangıcı: parametre boyutu uyuşmuyor")
        m = len(snap.bonds)
        mu0 = np.where(np.isfinite(static_fit.err_bp) & ~snap.benchmark, static_fit.err_bp, 0.0) / 1e4
        s0 = np.concatenate([mu0, np.zeros(m)])
        p = len(theta)
        P = np.zeros((p + 2 * m, p + 2 * m))
        P[:p, :p] = (cfg.kf_init_bp / 1e4) ** 2 * self._corr(loc)
        P[p:p + m, p:p + m] = np.eye(m) * (cfg.kf_spread_init_bp / 1e4) ** 2
        P[p + m:, p + m:] = np.eye(m) * (cfg.kf_dev_sd_bp / 1e4) ** 2
        curve = self._curve(theta, bounds, knots, _anc(snap))
        return KFState(date=snap.date, settle=snap.settle, bounds=bounds, knots=knots, anchor=_anc(snap),
                       theta=theta, isins=list(snap.isins), s=s0, P=P, curve=curve)

    # ------------------------------------------------------------------ tahmin
    def predict(self, prev: KFState, snap: Snapshot, events=None):
        cfg = self.cfg
        regime_hit = False

        def regime_hit_mask(isins):
            out = np.zeros(len(isins))
            sub = events.df[(events.df["type"] == "REJIM") & (events.df["date"] > prev.date)
                            & (events.df["date"] <= snap.date)]
            for r in sub.itertuples():
                for j, isin in enumerate(isins):
                    if r.isin == "" or r.isin == isin:
                        out[j] = 1.0
            return out

        if events is not None and not events.empty:
            rs = events.df[(events.df["type"] == "REJIM") & (events.df["date"] > prev.date)
                           & (events.df["date"] <= snap.date)]
            regime_hit = len(rs) > 0
        bounds, knots = self.fitter.layout(snap)
        loc = self._locations(bounds, knots, _anc(snap))
        dt = (snap.settle - prev.settle).days / 365.0
        nbd = max(int(np.busday_count(prev.date.date(), snap.date.date())), 1)

        # θ: takvim tutarlı eşleme (doğrusal) -> A
        base = prev.curve.fwd(loc + dt)
        p_prev, p = prev.p, len(loc)
        A = np.zeros((p, p_prev))
        for k in range(p_prev):
            th = prev.theta.copy()
            th[k] += 1e-4
            c = self._curve(th, prev.bounds, prev.knots, prev.anchor)
            A[:, k] = (c.fwd(loc + dt) - base) / 1e-4
        theta_pred = base
        C = self._corr(loc)
        Q = (cfg.kf_q_bp_day / 1e4) ** 2 * nbd * C
        decided = [d for d in cfg.ppk_dates if prev.date < pd.Timestamp(d) <= snap.date]
        if decided:
            wj = np.exp(-np.maximum(loc, 0) / cfg.kf_jump_horizon_years)
            Q = Q + (cfg.kf_jump_bp / 1e4) ** 2 * np.outer(wj, wj) * C

        # μ, d: seri eşleme
        isins = list(snap.isins)
        m = len(isins)
        m_prev = len(prev.isins)
        prev_idx = {isin: j for j, isin in enumerate(prev.isins)}
        cont = np.array([prev_idx.get(i, -1) for i in isins])
        ok = cont >= 0
        ci = cont[ok]
        # yeni durum indeksi -> eski durum indeksi (spread bloğu içinde)
        new_pos = np.concatenate([np.where(ok)[0], m + np.where(ok)[0]])
        old_pos = np.concatenate([ci, m_prev + ci])
        phi = 2.0 ** (-nbd / cfg.kf_dev_halflife_days)
        F_sp = np.concatenate([np.ones(m), np.full(m, phi)])  # köşegen geçiş

        Pp = prev.P
        Ptt_prev = Pp[:p_prev, :p_prev]
        Pts_prev = Pp[:p_prev, p_prev:]
        Pss_prev = Pp[p_prev:, p_prev:]

        n_s = 2 * m
        P = np.zeros((p + n_s, p + n_s))
        P[:p, :p] = A @ Ptt_prev @ A.T + Q
        s_prev_full = np.zeros(n_s)
        s_prev_full[new_pos] = prev.s[old_pos]
        s_pred = F_sp * s_prev_full
        Pts = np.zeros((p, n_s))
        Pts[:, new_pos] = A @ Pts_prev[:, old_pos]
        Pts = Pts * F_sp[None, :]
        P[:p, p:] = Pts
        P[p:, :p] = Pts.T
        Pss = np.zeros((n_s, n_s))
        Pss[np.ix_(new_pos, new_pos)] = Pss_prev[np.ix_(old_pos, old_pos)]
        Pss = Pss * np.outer(F_sp, F_sp)
        q_mu = (cfg.kf_mean_q_bp_day / 1e4) ** 2 * nbd
        q_d = (cfg.kf_dev_sd_bp / 1e4) ** 2 * (1 - phi ** 2)
        idx_mu = np.arange(m)
        idx_d = m + np.arange(m)
        Pss[idx_mu[ok], idx_mu[ok]] += q_mu
        Pss[idx_d[ok], idx_d[ok]] += q_d
        Pss[idx_mu[~ok], idx_mu[~ok]] = (cfg.kf_spread_init_bp / 1e4) ** 2
        Pss[idx_d[~ok], idx_d[~ok]] = (cfg.kf_dev_sd_bp / 1e4) ** 2
        if snap.event_excl is not None and snap.event_excl.any():
            ev = np.where(snap.event_excl)[0]
            Pss[idx_mu[ev], idx_mu[ev]] += (0.5 * cfg.kf_event_spread_bp / 1e4) ** 2
            Pss[idx_d[ev], idx_d[ev]] += (cfg.kf_event_spread_bp / 1e4) ** 2
        if regime_hit:
            Pss[idx_mu, idx_mu] += (cfg.kf_regime_bp / 1e4) ** 2 * regime_hit_mask(isins)
        P[p:, p:] = Pss
        P = 0.5 * (P + P.T)
        return dict(bounds=bounds, knots=knots, anchor=_anc(snap), theta=theta_pred, s=s_pred, P=P,
                    isins=isins, p=p)

    # ------------------------------------------------------------------ güncelleme
    def update(self, pred: dict, snap: Snapshot) -> KFDay:
        cfg = self.cfg
        p, m = pred["p"], len(pred["isins"])
        n_x = p + 2 * m
        bounds, knots, anchor = pred["bounds"], pred["knots"], pred["anchor"]
        x_pred = np.concatenate([pred["theta"], pred["s"]])
        P_pred = pred["P"]

        two_sided = np.isfinite(snap.ba_bp)
        obs_mask = snap.has_quote & (two_sided | cfg.kf_use_last_only)
        obs = np.where(obs_mask)[0]
        bench = np.where(snap.benchmark)[0]
        n_o, n_b = len(obs), len(bench)
        y_obs = snap.y_mid[obs]
        two = np.isfinite(snap.ba_bp[obs])
        r = np.where(two, np.maximum(snap.ba_bp[obs] / 2, cfg.kf_obs_floor_bp), cfg.kf_last_only_bp) / 1e4
        Hp, zp, Rp = self._prior_rows(bounds, anchor, p)
        n_p = len(zp)
        R = np.concatenate([r ** 2, np.full(n_b, (cfg.kf_bench_sd_bp / 1e4) ** 2), Rp])

        def h_and_H(x):
            th, sp = x[:p], x[p:]
            tot = sp[:m] + sp[m:]
            c = self._curve(th, bounds, knots, anchor)
            y_all = self._yields(snap, c)
            J_all = self._jac_theta(snap, th, bounds, knots, anchor, y_all)
            n = n_o + n_b + n_p
            H = np.zeros((n, n_x))
            H[:n_o, :p] = J_all[obs]
            H[np.arange(n_o), p + obs] = 1.0
            H[np.arange(n_o), p + m + obs] = 1.0
            H[n_o + np.arange(n_b), p + bench] = 1.0
            H[n_o + np.arange(n_b), p + m + bench] = 1.0
            H[n_o + n_b:, :p] = Hp
            hx = np.concatenate([y_all[obs] + tot[obs], tot[bench], Hp @ th])
            return hx, H, y_all, J_all, c

        z = np.concatenate([y_obs, np.zeros(n_b), zp])
        x = x_pred.copy()
        hx, H, _, _, _ = h_and_H(x)
        # güncelleme öncesi inovasyon -> Huber ile aşırı uçların gürültüsünü büyüt
        S0 = H @ P_pred @ H.T + np.diag(R)
        v0 = z - hx
        u = v0 / np.sqrt(np.diag(S0))
        infl = np.ones_like(R)
        big = np.abs(u[:n_o]) > cfg.kf_huber_k
        infl[:n_o][big] = (np.abs(u[:n_o][big]) / cfg.kf_huber_k) ** 2
        R_eff = R * infl
        innov = np.full(m, np.nan)
        innov_sd = np.full(m, np.nan)
        innov[obs] = v0[:n_o] * 1e4
        innov_sd[obs] = np.sqrt(np.diag(S0)[:n_o]) * 1e4

        for _ in range(cfg.kf_iters):
            S = H @ P_pred @ H.T + np.diag(R_eff)
            K = np.linalg.solve(S, H @ P_pred).T  # P Hᵀ S⁻¹ (S simetrik)
            x_new = x_pred + K @ (z - hx - H @ (x_pred - x))
            step = np.max(np.abs(x_new - x))
            x = x_new
            hx, H, y_all, J_all, curve = h_and_H(x)
            if step < 1e-7:
                break
        S = H @ P_pred @ H.T + np.diag(R_eff)
        K = np.linalg.solve(S, H @ P_pred).T
        IKH = np.eye(n_x) - K @ H
        P = IKH @ P_pred @ IKH.T + K @ np.diag(R_eff) @ K.T  # Joseph
        P = 0.5 * (P + P.T)

        theta, s = x[:p], x[p:]
        mu, dev = s[:m], s[m:]
        # seri bazında belirsizlik:  fair_i = Y_i(θ) + μ_i + d_i
        G = np.zeros((m, n_x))
        G[:, :p] = J_all
        G[np.arange(m), p + np.arange(m)] = 1.0
        G[np.arange(m), p + m + np.arange(m)] = 1.0
        var_fair = np.maximum(np.einsum("ij,jk,ik->i", G, P, G), 0)
        Ptt = P[:p, :p]
        var_curve = np.einsum("ij,jk,ik->i", J_all, Ptt, J_all)
        Pmm = np.diag(P)[p:p + m]
        Pdd = np.diag(P)[p + m:]
        Pmd = np.diag(P[p:p + m, p + m:])
        var_spread = np.maximum(Pmm + Pdd + 2 * Pmd, 0)

        # LOO: q_i = h_i P h_iᵀ / R_i ;  e_loo = e / (1 - q)
        e_post = (z - hx)[:n_o]
        Ho = H[:n_o]
        q = np.einsum("ij,jk,ik->i", Ho, P, Ho) / R_eff[:n_o]
        q = np.clip(q, 0, 0.999)
        loo = np.full(m, np.nan)
        loo_sd = np.full(m, np.nan)
        loo[obs] = e_post / (1 - q) * 1e4
        loo_sd[obs] = np.sqrt(R_eff[:n_o] / (1 - q)) * 1e4

        state = KFState(date=snap.date, settle=snap.settle, bounds=bounds, knots=knots, anchor=anchor,
                        theta=theta, isins=pred["isins"], s=s, P=P, curve=curve)
        return KFDay(state=state, isins=list(snap.isins), y_curve=y_all, y_fair=y_all + mu + dev,
                     spread_bp=(mu + dev) * 1e4, perm_bp=mu * 1e4, dev_bp=dev * 1e4, dev_sd_bp=np.sqrt(Pdd) * 1e4,
                     sd_curve_bp=np.sqrt(np.maximum(var_curve, 0)) * 1e4, sd_spread_bp=np.sqrt(var_spread) * 1e4,
                     sd_fair_bp=np.sqrt(var_fair) * 1e4, innov_bp=innov, innov_sd_bp=innov_sd, loo_bp=loo,
                     loo_sd_bp=loo_sd, observed=obs_mask)

    def step(self, prev: KFState | None, snap: Snapshot, static_fit, events=None) -> KFDay:
        if prev is None:
            st = self.init(snap, static_fit)
            pred = dict(bounds=st.bounds, knots=st.knots, anchor=st.anchor, theta=st.theta, s=st.s, P=st.P,
                        isins=st.isins, p=st.p)
        else:
            pred = self.predict(prev, snap, events)
        return self.update(pred, snap)

    # ------------------------------------------------------------------ bulut örnekleri
    def sample_curves(self, day: KFDay, n: int = 400, seed: int = 0, var_scale: float = 1.0):
        st = day.state
        p = st.p
        rng = np.random.default_rng(seed)
        X = rng.multivariate_normal(st.theta, st.P[:p, :p] * var_scale, size=n, method="eigh")
        return [self._curve(x, st.bounds, st.knots, st.anchor) for x in X]

    def step_change_stats(self, day: KFDay, ppk_effective: list) -> pd.DataFrame:
        """PPK sonrası ima edilen gecelik değişim (basit %) ve belirsizliği (Δ yöntemi)."""
        st = day.state
        p = st.p
        rows = []
        for d_eff in ppk_effective:
            t = (pd.Timestamp(d_eff) - st.settle).days / 365.0
            if t <= 0:
                continue

            def chg(theta):
                c = self._curve(theta, st.bounds, st.knots, st.anchor)
                fb, fa = c.fwd(np.array([max(t - 1e-6, 0), t + 1e-6]))
                return 365 * (np.expm1(fa / 365) - np.expm1(fb / 365))

            base = chg(st.theta)
            g = np.zeros(p)
            for k in range(p):
                th = st.theta.copy()
                th[k] += 1e-5
                g[k] = (chg(th) - base) / 1e-5
            sd = float(np.sqrt(max(g @ st.P[:p, :p] @ g, 0)))
            rows.append({"etkin_tarih": pd.Timestamp(d_eff).date(), "ima_değişim_bp": base * 1e4, "sd_bp": sd * 1e4})
        return pd.DataFrame(rows)
