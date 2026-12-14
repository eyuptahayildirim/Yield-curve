"""İki katmanlı eğri.

Katman 1 — Fiyatlama / hedge eğrisi (PricingCurve)
    Anlık forward f(t):
      * [0, ilk PPK)                  : ilk segment — TLREF'e YUMUŞAK bağlı (ceza ile); kısa bonolar
                                        TLREF'ten kalıcı farklıysa aradaki fark "kısa uç bazı" olarak çıkar
      * PPK tarihleri arası           : sabit (basamak) — her toplantıda sıçrayabilir
      * son bilinen PPK'dan sonra     : düğümler arası doğrusal; en uzun serinin vadesinden sonra düz
                                        (veri olmayan bölgede forward uydurulmaz)
    D(t) = exp(-∫ f). Ağırlıklı en küçük kareler (getiri-bp cinsinden fiyat hatası),
    gösterge tahvillere yüksek ağırlık, basamak ve eğrilik cezası, soft-L1 sağlam kayıp.

Katman 2 — Adil değer eğrisi
    Varsayılan: aynı PPK-basamaklı yapı, ama göstergeye ekstra ağırlık yok, daha az düğüm
    ve daha güçlü pürüzsüzlük cezası. Amacı fiyatlamak değil, sapma (rich/cheap) üretmek.
    Karşılaştırma için klasik Svensson da (SvenssonCurve) her gün tahmin edilir.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from .bonds import CFBlock, model_yields
from .config import Config
from .data import Snapshot


# ====================================================================== temel sınıf
class DiscountCurve:
    def df(self, t):
        return np.exp(-self.cum(np.asarray(t, dtype=float)))

    def cum(self, t):  # ∫0^t f
        raise NotImplementedError

    def zero_cont(self, t):
        t = np.maximum(np.asarray(t, dtype=float), 1e-6)
        return self.cum(t) / t

    def zero_annual(self, t):
        return np.expm1(self.zero_cont(t))

    def fwd(self, t):
        raise NotImplementedError

    def par_yield_annual(self, T, freq: int = 2):
        """Kuponlu par tahvilin (Hazine takvimi: 182 günde bir kupon) yıllık bileşik getirisi.
        Kupon dönemi faizi r ise yıllık bileşik = (1 + r)^(365/182) - 1 — seri getirileriyle aynı konvansiyon."""
        from .bonds import coupon_period_days

        T = np.atleast_1d(np.asarray(T, dtype=float))
        out = np.empty_like(T)
        pdays = coupon_period_days(freq)
        h = pdays / 365.0
        for k, tt in enumerate(T):
            if tt <= h:
                out[k] = (1.0 / self.df(tt)) ** (1.0 / tt) - 1.0
                continue
            times = tt - np.arange(int(np.ceil(tt / h - 1e-9)))[::-1] * h  # vadeden geriye kupon tarihleri
            times = times[times > 1e-9]
            dfs = self.df(times)
            acc_frac = 1.0 - times[0] / h  # işlemiş faiz oranı (dönem başından bugüne)
            # temiz fiyat = 100  <=>  kirli = 100 + işlemiş faiz
            r = (1.0 - dfs[-1]) / (dfs.sum() - acc_frac)
            out[k] = (1.0 + r) ** (365.0 / pdays) - 1.0
        return out

    def price(self, block: CFBlock):
        return block.price(self.df)


# ====================================================================== katman 1
class PricingCurve(DiscountCurve):
    def __init__(self, step_bounds: np.ndarray, step_fwds: np.ndarray, knots: np.ndarray, knot_fwds: np.ndarray):
        self.s = np.asarray(step_bounds, dtype=float)  # [0, p1, ..., pK]
        self.fs = np.asarray(step_fwds, dtype=float)  # uzunluk K
        self.k = np.asarray(knots, dtype=float)  # [pK, k1, ..., kN]
        self.g = np.asarray(knot_fwds, dtype=float)
        self.Cs = np.concatenate([[0.0], np.cumsum(self.fs * np.diff(self.s))])
        dk = np.diff(self.k)
        self.Cg = self.Cs[-1] + np.concatenate([[0.0], np.cumsum(0.5 * (self.g[:-1] + self.g[1:]) * dk)])

    def cum(self, t):
        t = np.asarray(t, dtype=float)
        out = np.empty_like(t)
        sK = self.s[-1]
        m1 = t < sK
        if m1.any():
            j = np.clip(np.searchsorted(self.s, t[m1], side="right") - 1, 0, len(self.fs) - 1)
            out[m1] = self.Cs[j] + self.fs[j] * (t[m1] - self.s[j])
        kN = self.k[-1]
        m2 = (~m1) & (t < kN)
        if m2.any():
            tt = t[m2]
            j = np.clip(np.searchsorted(self.k, tt, side="right") - 1, 0, len(self.k) - 2)
            dt = tt - self.k[j]
            slope = (self.g[j + 1] - self.g[j]) / (self.k[j + 1] - self.k[j])
            out[m2] = self.Cg[j] + self.g[j] * dt + 0.5 * slope * dt * dt
        m3 = (~m1) & (~m2)
        if m3.any():
            out[m3] = self.Cg[-1] + self.g[-1] * (t[m3] - kN)
        return out

    def fwd(self, t):
        t = np.asarray(t, dtype=float)
        out = np.empty_like(t)
        sK = self.s[-1]
        m1 = t < sK
        if m1.any():
            j = np.clip(np.searchsorted(self.s, t[m1], side="right") - 1, 0, len(self.fs) - 1)
            out[m1] = self.fs[j]
        m2 = ~m1
        if m2.any():
            out[m2] = np.interp(t[m2], self.k, self.g)
        return out


@dataclass
class FitResult:
    curve: DiscountCurve
    params: np.ndarray
    used: np.ndarray  # tahminde kullanılan tahviller
    y_model: np.ndarray  # tüm tahviller için model getirisi (yıllık bileşik)
    err_bp: np.ndarray  # piyasa - model (bp), kotasyon yoksa NaN
    rmse_bp: float  # ağırlıklı, kullanılanlar üzerinde
    success: bool
    # Belirsizlik (posterior) hesabı için: son çözümün Jacobian'ı, artıkları ve veri satırı sayısı
    jac: np.ndarray | None = None
    fun: np.ndarray | None = None
    n_data: int = 0
    zero_prem: float = 0.0  # kuponsuz primi (sürekli faiz, ondalık; − = bonolar eğrinin altında / pahalı)
    prem_used: bool = False  # o gün prim ayrıca tahmin edilebildi mi


class PricingCurveFitter:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def layout(self, snap: Snapshot):
        """Basamak sınırları ve düğümler (takas tarihine göre yıl)."""
        settle = snap.settle
        ppk = [(d - settle).days / 365.0 for d in self.cfg.ppk_effective()]
        ppk = sorted(p for p in ppk if p > 0)
        bounds = np.array([0.0] + ppk)
        sK = bounds[-1]
        max_t = max((t[-1] for t, _ in snap.block.per_bond), default=10.0)
        gap = self.cfg.min_knot_gap_after_steps
        # düğümler yalnızca verinin olduğu bölgede: en uzun serinin vadesinden sonra forward düz
        inner = [k for k in self.cfg.knot_tenors if sK + gap < k < max_t - 0.5]
        last = max(float(max_t), sK + gap)
        knots = [sK] + inner + [last]
        return bounds, np.array(knots)

    @staticmethod
    def _n_free_steps(K: int, anchor) -> int:
        return K  # ilk segment de serbest (TLREF'e yumuşak ceza ile bağlı)

    def _unpack(self, x, bounds, knots, anchor):
        K = len(bounds) - 1
        g = x[K:]
        if K == 0:  # gelecekte PPK yok: çok kısa tek bir başlangıç segmenti
            return PricingCurve(np.array([0.0, 1e-9]), np.array([g[0]]), knots, g)
        return PricingCurve(bounds, x[:K], knots, g)

    @staticmethod
    def _zero_t(snap: Snapshot) -> np.ndarray:
        """Kuponsuz serilerin vadesi (yıl); kuponlularda NaN."""
        return np.array([t[-1] if b.is_zero else np.nan for b, (t, _) in zip(snap.bonds, snap.block.per_bond)])

    def prices_with_premium(self, snap: Snapshot, curve, b: float) -> np.ndarray:
        """Bütün seriler için model kirli fiyatı; kuponsuzlar kuponsuz primiyle (exp(-b t))."""
        p = snap.block.price(curve.df)
        if b:
            zt = self._zero_t(snap)
            m = np.isfinite(zt)
            p = p.copy()
            p[m] = p[m] * np.exp(-b * zt[m])
        return p

    def fit(self, snap: Snapshot, init: np.ndarray | None = None, exclude: np.ndarray | None = None,
            use_benchmark_mult: bool = True, init_prem: float = 0.0, prior_prem: float | None = None) -> FitResult:
        cfg = self.cfg
        bounds, knots = self.layout(snap)
        K = len(bounds) - 1
        # çıpa: pipeline doldurduysa TLREF + son ölçülen baz (ve ağırlığı), yoksa TLREF
        anchor = snap.anchor_fit if getattr(snap, "anchor_fit", None) is not None else snap.anchor_cont
        lam_anchor = (snap.lam_anchor_fit if getattr(snap, "lam_anchor_fit", None) is not None
                      else getattr(cfg, "lam_anchor", 0.0))
        n_par = self._n_free_steps(K, anchor) + len(knots)

        used = snap.has_quote.copy()
        if exclude is not None:
            used &= ~exclude
        w = snap.weight * np.where(use_benchmark_mult & snap.benchmark, cfg.benchmark_mult, 1.0)

        if init is not None and len(init) == n_par + 1:  # bir PPK tarihi geride kaldı
            init = np.asarray(init)[1:]
        if init is not None and len(init) == n_par - 1:  # yeni düğüm eklendi
            init = np.concatenate([init, init[-1:]])
        if init is None or len(init) != n_par:
            ok = np.isfinite(snap.y_mid)
            y_cont = np.log1p(np.nanmedian(snap.y_mid[ok])) if ok.any() else 0.3
            init = np.full(n_par, y_cont)
            if anchor is not None:
                init[:] = 0.5 * (anchor + y_cont)
        lo, hi = getattr(cfg, "fwd_bounds", (-0.5, 3.0))
        init = np.clip(np.asarray(init, dtype=float), lo + 1e-6, hi - 1e-6)

        sq_step, sq_step2, sq_curv = np.sqrt(cfg.lam_step), np.sqrt(cfg.lam_step2), np.sqrt(cfg.lam_curv)
        sq_anchor = np.sqrt(lam_anchor) if anchor is not None else 0.0
        dk = np.diff(knots)
        hub_all = np.ones(len(snap.bonds))
        zt_all = self._zero_t(snap)
        is_z = np.isfinite(zt_all)
        mat_all = np.array([t[-1] for t, _ in snap.block.per_bond])
        # kuponsuz primi ancak kısa uçta kuponlu seri de varsa ayırt edilebilir
        use_prem = (getattr(cfg, "zero_premium", False) and (used & is_z).sum() >= 2
                    and (used & ~is_z & (mat_all < 1.5)).sum() >= 1)
        sq_prem = np.sqrt(getattr(cfg, "lam_zero_premium", 1e-6))
        # prim günden güne yavaş değişir: önceki günün tahminine yumuşak bağ (gürültüyü süzer, kalıcı primi biriktirir)
        sq_prem_tv = np.sqrt(getattr(cfg, "lam_zero_premium_tv", 0.0)) if prior_prem is not None else 0.0
        x0 = np.concatenate([init, [init_prem if use_prem else 0.0]]) if use_prem else init
        lo_v = np.concatenate([np.full(n_par, lo), [-0.15]]) if use_prem else lo
        hi_v = np.concatenate([np.full(n_par, hi), [0.15]]) if use_prem else hi
        if use_prem:
            x0[-1] = float(np.clip(x0[-1], -0.149, 0.149))
        # bugün ayırt edilemiyorsa (kısa kuponlu yok / bono az) dünkü prim sabit uygulanır, sıfırlanmaz
        fixed_prem = (float(prior_prem) if (not use_prem and prior_prem is not None
                                            and getattr(cfg, "zero_premium", False)) else 0.0)
        init = x0
        for it in range(4):  # Huber IRLS + aşırı uç baskıları ayıklama
            idx = np.where(used)[0]
            sub = snap.block.subset(used)
            p_mkt = snap.dirty_mid[idx]
            scale = 1e4 / (p_mkt * snap.dmod[idx])
            ww = w[idx] / np.mean(w[idx])
            sw = np.sqrt(ww * hub_all[idx])
            zt = zt_all[idx]
            zm = np.isfinite(zt)

            def resid(x):
                c = self._unpack(x[:n_par], bounds, knots, anchor)
                pm = sub.price(c.df)
                b_now = x[-1] if use_prem else fixed_prem
                if b_now:
                    pm = np.where(zm, pm * np.exp(-b_now * np.nan_to_num(zt)), pm)
                e = sw * (pm - p_mkt) * scale
                path = np.concatenate([c.fs, c.g[:1]])  # basamaklar + eğriye geçiş
                pen = [sq_step * np.diff(path) * 1e4]
                # 2. fark (zikzak) cezası: TLREF varsa ilk segment hariç — ilk segment TLREF'e yumuşak bağlı;
                # kısa bonolar TLREF'ten farklıysa (baz) bu ceza farkı sonraki basamaklara yaymasın
                p2 = path[1:] if sq_anchor > 0 else path
                if len(p2) >= 3:
                    pen.append(sq_step2 * np.diff(p2, 2) * 1e4)
                if len(knots) >= 3:
                    sl = np.diff(c.g) / dk
                    pen.append(sq_curv * np.diff(sl) * 1e4)
                if sq_anchor > 0:  # ilk segment ≈ çıpa (yumuşak)
                    pen.append(np.array([sq_anchor * (c.fs[0] - anchor) * 1e4]))
                if use_prem:
                    pen.append(np.array([sq_prem * x[-1] * 1e4]))
                    if sq_prem_tv > 0:
                        pen.append(np.array([sq_prem_tv * (x[-1] - prior_prem) * 1e4]))
                return np.concatenate([e] + pen)

            sol = least_squares(resid, init, method="trf", loss="linear",
                                bounds=(lo_v, hi_v), x_scale=0.05, max_nfev=2000)
            init = sol.x
            curve = self._unpack(sol.x[:n_par], bounds, knots, anchor)
            prem = float(sol.x[-1]) if use_prem else fixed_prem
            p_all = self.prices_with_premium(snap, curve, prem)
            y_model = model_yields(snap.block, p_all, snap.y_mid)
            err = (snap.y_mid - y_model) * 1e4
            e_used = err[used]
            mad = 1.4826 * np.median(np.abs(e_used - np.median(e_used))) if len(e_used) > 3 else np.inf
            thr = max(cfg.hard_outlier_bp, cfg.hard_outlier_mad_k * mad)
            gross = np.abs(np.nan_to_num(err)) > getattr(cfg, "benchmark_gross_bp", np.inf)
            drop = used & (np.abs(np.nan_to_num(err)) > thr) & (~snap.benchmark | gross)
            new_hub = np.where(np.isfinite(err), np.minimum(1.0, cfg.robust_scale_bp / np.maximum(np.abs(err), 1e-9)), 1.0)
            if it == 3 or (not drop.any() and np.allclose(new_hub[used], hub_all[used], atol=0.05)):
                break
            used = used & ~drop
            hub_all = new_hub

        ww_all = w[used] / np.mean(w[used])
        rmse = float(np.sqrt(np.sum(ww_all * err[used] ** 2) / np.sum(ww_all)))
        return FitResult(curve=curve, params=sol.x[:n_par], used=used, y_model=y_model, err_bp=err, rmse_bp=rmse,
                         success=bool(sol.success), jac=sol.jac[:, :n_par], fun=sol.fun, n_data=len(idx),
                         zero_prem=prem, prem_used=bool(use_prem))


# ====================================================================== katman 2
class SvenssonCurve(DiscountCurve):
    def __init__(self, b0, b1, b2, b3, tau1, tau2):
        self.b = np.array([b0, b1, b2, b3], dtype=float)
        self.tau1, self.tau2 = float(tau1), float(tau2)

    @staticmethod
    def _loads(t, tau):
        x = np.maximum(t, 1e-8) / tau
        l1 = -np.expm1(-x) / x
        return l1, l1 - np.exp(-x)

    def zero_cont(self, t):
        t = np.asarray(t, dtype=float)
        a1, a2 = self._loads(t, self.tau1)
        _, a3 = self._loads(t, self.tau2)
        return self.b[0] + self.b[1] * a1 + self.b[2] * a2 + self.b[3] * a3

    def cum(self, t):
        t = np.asarray(t, dtype=float)
        return self.zero_cont(t) * t

    def fwd(self, t):
        t = np.asarray(t, dtype=float)
        x1, x2 = t / self.tau1, t / self.tau2
        return (self.b[0] + self.b[1] * np.exp(-x1) + self.b[2] * x1 * np.exp(-x1)
                + self.b[3] * x2 * np.exp(-x2))


class SvenssonFitter:
    def __init__(self, cfg: Config):
        self.cfg = cfg

    def fit(self, snap: Snapshot, init: np.ndarray | None = None, exclude: np.ndarray | None = None) -> FitResult:
        cfg = self.cfg
        used = snap.has_quote.copy()
        if exclude is not None:
            used &= ~exclude
        idx = np.where(used)[0]
        sub = snap.block.subset(used)
        p_mkt = snap.dirty_mid[idx]
        scale = 1e4 / (p_mkt * snap.dmod[idx])
        w = snap.weight * np.where(cfg.sv_use_benchmark_mult & snap.benchmark, cfg.benchmark_mult, 1.0)
        ww = w[idx] / np.mean(w[idx])
        sw = np.sqrt(ww)

        fix = cfg.sv_fix_tau
        if init is None:
            mat = np.array([t[-1] for t, _ in snap.block.per_bond])[idx]
            yc = np.log1p(snap.y_mid[idx])
            order = np.argsort(mat)
            long_y = np.mean(yc[order[-3:]])
            short_y = np.mean(yc[order[:3]])
            init = np.array([long_y, short_y - long_y, 0.0, 0.0] + ([] if fix else [cfg.sv_tau1, cfg.sv_tau2]))
        elif fix:
            init = np.asarray(init)[:4]

        def make(x):
            if fix:
                return SvenssonCurve(*x[:4], cfg.sv_tau1, cfg.sv_tau2)
            return SvenssonCurve(*x)

        lo = [0.0, -2.0, -3.0, -3.0] + ([] if fix else [0.05, 0.5])
        hi = [2.0, 2.0, 3.0, 3.0] + ([] if fix else [5.0, 20.0])
        init = np.clip(init, np.array(lo) + 1e-9, np.array(hi) - 1e-9)
        hub = np.ones(len(idx))
        for _ in range(3):  # Huber IRLS
            sw_h = sw * np.sqrt(hub)

            def resid_h(x):
                c = make(x)
                return sw_h * (sub.price(c.df) - p_mkt) * scale

            sol = least_squares(resid_h, init, method="trf", loss="linear", bounds=(lo, hi), x_scale=0.05,
                                max_nfev=2000)
            init = sol.x
            curve = make(sol.x)
            p_all = snap.block.price(curve.df)
            y_model = model_yields(snap.block, p_all, snap.y_mid)
            err = (snap.y_mid - y_model) * 1e4
            new_hub = np.minimum(1.0, cfg.robust_scale_bp / np.maximum(np.abs(np.nan_to_num(err[idx])), 1e-9))
            if np.allclose(new_hub, hub, atol=0.05):
                break
            hub = new_hub
        rmse = float(np.sqrt(np.sum(ww * err[idx] ** 2) / np.sum(ww)))
        return FitResult(curve=curve, params=sol.x, used=used, y_model=y_model, err_bp=err, rmse_bp=rmse,
                         success=bool(sol.success))
