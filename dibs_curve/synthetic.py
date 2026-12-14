"""Test için Türkiye benzeri sentetik DİBS piyasası.

GERÇEK VERİ DEĞİLDİR. Kodu Bloomberg olmadan uçtan uca çalıştırmak ve modelin
bilinen "doğru" değerleri ne kadar geri bulduğunu ölçmek için kullanılır.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bonds import Bond, price_from_yield, yield_from_price
from .config import Config
from .data import settle_date


class _GridCurve:
    def __init__(self, grid, fwd):
        self.grid = grid
        self.cum_grid = np.concatenate([[0.0], np.cumsum(0.5 * (fwd[1:] + fwd[:-1]) * np.diff(grid))])

    def df(self, t):
        return np.exp(-np.interp(t, self.grid, self.cum_grid))

    def zero_annual(self, t):
        t = np.maximum(np.asarray(t, float), 1e-6)
        return np.expm1(np.interp(t, self.grid, self.cum_grid) / t)


def _isin(mat: pd.Timestamp, k: int, prefix="TRT") -> str:
    # Gerçek ISIN'lerle karışmasın diye "SYN" önekli sahte kimlikler
    return f"SYN{prefix}{mat.strftime('%d%m%y')}{k:02d}"


def make_synthetic(asof="2026-12-09", n_days=230, seed=7, cfg: Config | None = None, with_events: bool = True):
    cfg = cfg or Config()
    rng = np.random.default_rng(seed)
    asof = pd.Timestamp(asof)
    # Türkiye iş günleri (resmi tatiller hariç) — gerçek veriyle aynı takvim; valör = fiyat günü (T+0)
    from .takvim import TrCalendar

    _cal = TrCalendar()
    _all = pd.bdate_range(end=asof, periods=int(n_days * 1.08) + 25)
    dates = pd.DatetimeIndex([d for d in _all if _cal.is_business_day(d)][-n_days:])
    start = dates[0]
    ppk_eff = cfg.ppk_effective()

    # ------------------------------------------------------------ tahvil evreni
    bonds, tiers = [], {}
    k = 0
    for m_days in np.linspace(-250, 320, 12):  # hazine bonoları (bir kısmı geçmişte itfa)
        mat = (asof + pd.Timedelta(days=int(m_days))).normalize()
        while mat.weekday() >= 5:
            mat += pd.Timedelta(days=1)
        b = Bond(_isin(mat, k, "TRB"), f"HAZİNE BONOSU {mat.date()}", mat, 0.0, 0, "ZERO",
                 issue_date=mat - pd.Timedelta(days=364))
        bonds.append(b)
        tiers[b.isin] = 3 if k % 3 else 2
        k += 1
    fixed_specs = [  # (vadeye yıl @asof, orijinal vade)
        (0.45, 2), (0.9, 5), (1.25, 2), (1.6, 5), (1.95, 2), (2.3, 5), (2.75, 10), (3.2, 5), (3.6, 10),
        (4.05, 5), (4.45, 10), (4.85, 5), (5.3, 10), (5.8, 10), (6.4, 10), (7.0, 10), (7.6, 10), (8.2, 10),
        (8.7, 10), (9.3, 10), (9.85, 10),
    ]
    for ttm, tenor in fixed_specs:
        mat = (asof + pd.Timedelta(days=int(ttm * 365))).normalize()
        while mat.weekday() >= 5:
            mat += pd.Timedelta(days=1)
        issue = mat - pd.DateOffset(years=tenor)
        yr = issue.year
        cpn = (rng.uniform(9, 16) if yr < 2023 else rng.uniform(17, 27) if yr < 2025 else rng.uniform(29, 38))
        cpn = round(cpn * 10) / 10
        b = Bond(_isin(mat, k), f"DİBS %{cpn} {mat.date()}", mat, cpn, 2, "FIXED", issue_date=issue)
        bonds.append(b)
        tiers[b.isin] = 3
        k += 1
    # göstergeler: ~2y, ~5y, ~10y ve 9 aylık bono
    def nearest(target, kind):
        c = [b for b in bonds if b.kind == kind]
        return min(c, key=lambda b: abs((b.maturity - asof).days / 365 - target))
    for tgt, kind in [(1.95, "FIXED"), (4.85, "FIXED"), (9.85, "FIXED"), (0.7, "ZERO")]:
        tiers[nearest(tgt, kind).isin] = 1
    fixed = [b for b in bonds if b.kind == "FIXED" and tiers[b.isin] != 1]
    for b in rng.choice(fixed, size=len(fixed) // 2, replace=False):
        tiers[b.isin] = 2
    # eğriye girmeyen türler (sınıflandırmayı göstermek için)
    extra = [
        Bond("SYNCPI020529", "TÜFE'YE ENDEKSLİ 2029", "2029-05-02", 2.5, 2, "CPI", issue_date="2024-05-08"),
        Bond("SYNFRN030730", "TLREF'E ENDEKSLİ 2030", "2030-07-03", 42.0, 4, "FLOAT", issue_date="2026-07-07"),
        Bond("TRDSYN200127", "KİRA SERTİFİKASI 2027", "2027-01-20", 0.0, 2, "CPI", issue_date="2022-01-26"),
    ]

    # ------------------------------------------------------------ gerçek eğri dinamiği
    grid = np.arange(0, 12.0 + 1 / 365, 1 / 365)
    r0 = 0.385  # gecelik (sürekli bileşik)
    L = 0.255  # uzun forward
    cut = 0.0125  # PPK başına beklenen indirim
    hump = 0.0
    curves, anchors = {}, {}
    prev = None
    for d in dates:
        if prev is not None:
            for p in ppk_eff:
                if prev < p <= d:  # PPK geçerlilik günü geldi
                    r0 += -cut + rng.normal(0, 0.004)
            L += rng.normal(0, 0.0004)
            cut = float(np.clip(cut + rng.normal(0, 0.0004), 0.0, 0.03))
            hump += rng.normal(0, 0.0005) - 0.02 * hump
        prev = d
        fut = [(p - d).days / 365 for p in ppk_eff if p > d]
        front = np.full_like(grid, r0)
        for j, tp in enumerate(fut):
            front[grid >= tp] -= cut * (0.85 ** j)
        t_last = fut[-1] if fut else 0.0
        w = np.exp(-np.maximum(grid - t_last, 0) / 1.5)
        f = L + (front - L) * w + hump * grid * np.exp(-grid / 2)
        curves[d] = _GridCurve(grid, f)
        anchors[d] = 100 * 365 * np.expm1(r0 / 365)

    # ------------------------------------------------------------ seriye özgü spread
    mu, phi, sig = {}, {}, {}
    for b in bonds:
        t = tiers[b.isin]
        mu[b.isin] = {1: rng.normal(-6, 2), 2: rng.normal(3, 6), 3: rng.normal(12, 8)}[t]
        hl = rng.uniform(3, 15)
        phi[b.isin] = np.exp(-np.log(2) / hl)
        sig[b.isin] = rng.uniform(4, 10) * np.sqrt(1 - phi[b.isin] ** 2)
    x = {b.isin: rng.normal(0, sig[b.isin] / np.sqrt(1 - phi[b.isin] ** 2)) for b in bonds}

    # ------------------------------------------------------------ olaylar (ayrı RNG; ana akışı bozmaz)
    rng_ev = np.random.default_rng(seed + 1000)
    amt_out = {b.isin: float(rng_ev.uniform(40_000, 150_000)) for b in bonds}  # milyon TL
    ev_rows, purchases = [], {}
    if with_events:
        fixed_long = [b for b in bonds if b.kind == "FIXED" and 4.0 <= (b.maturity - asof).days / 365 <= 9.5]
        targets = list(rng_ev.choice(fixed_long, size=min(3, len(fixed_long)), replace=False))
        recent = dates[-95:]
        for b in targets:
            for d in sorted(rng_ev.choice(recent, size=6, replace=False)):
                if b.issue_date is not None and d < b.issue_date:
                    continue
                amt = float(rng_ev.uniform(1000, 2500))
                purchases.setdefault(b.isin, []).append((pd.Timestamp(d), amt, rng_ev.uniform(8, 15)))
        regime_date = dates[len(dates) // 2]
        ev_rows.append({"date": regime_date, "isin": "", "type": "REJIM", "amount_mn": np.nan, "yield_pct": np.nan,
                        "note": "SENTETİK rejim değişikliği (ör. stopaj kararı)"})
    else:
        regime_date = None

    def event_component(isin, d):
        """TCMB alımının gerçek spread'e etkisi (bp): anlık sıçrama + kalıcı kıtlık primi."""
        tot = 0.0
        for (dk, amt, jump) in purchases.get(isin, []):
            if dk <= d:
                age = np.busday_count(dk.date(), d.date())
                perm = 3.0
                tot -= perm + (jump - perm) * np.exp(-age / 8.0)
        return tot

    rows, truth = [], []
    last_px = {}
    for d in dates:
        c = curves[d]
        for b in bonds:
            x[b.isin] = phi[b.isin] * x[b.isin] + rng.normal(0, sig[b.isin])
            if b.issue_date is not None and d < b.issue_date:
                continue
            if (b.maturity - d).days < cfg.min_days_to_maturity:
                continue
            # fiyat valörden kurulur (model de öyle değerler): T+1'de ertesi iş günü
            t, a, acc = b.cashflows(settle_date(d, cfg.settle_lag_days))
            y0 = yield_from_price(t, a, float(np.sum(a * c.df(t))))
            s_true = mu[b.isin] + x[b.isin] + event_component(b.isin, d)
            if regime_date is not None and d >= regime_date and b.kind == "ZERO" and tiers[b.isin] == 3:
                s_true += 10.0  # rejim sonrası bireysel ağırlıklı bonolarda kalıcı kayma
            y = y0 + s_true / 1e4
            for (dk, amt, jump) in purchases.get(b.isin, []):
                if dk == d:
                    ev_rows.append({"date": d, "isin": b.isin, "type": "TCMB_ALIM", "amount_mn": round(amt, 1),
                                    "yield_pct": round((y - 2e-4 + rng_ev.normal(0, 1.5e-4)) * 100, 4),
                                    "note": "SENTETİK doğrudan alım"})
            truth.append((d, b.isin, s_true, tiers[b.isin], y))
            tier = tiers[b.isin]
            p_q = {1: 1.0, 2: 0.85, 3: 0.35}[tier]
            vol = {1: rng.lognormal(np.log(2e9), 0.5), 2: rng.lognormal(np.log(1.5e8), 0.8),
                   3: rng.lognormal(np.log(8e6), 1.0) * (rng.random() < 0.4)}[tier]
            if rng.random() < p_q:
                ba = {1: rng.uniform(3, 7), 2: rng.uniform(8, 20), 3: rng.uniform(25, 60)}[tier]
                y_mid = y + rng.normal(0, ba / 5) / 1e4
                bid = price_from_yield(t, a, y_mid + ba / 2e4) - acc
                ask = price_from_yield(t, a, y_mid - ba / 2e4) - acc
                last = (bid + ask) / 2
                last_px[b.isin] = last
                rows.append((d, b.isin, bid, ask, last, vol))
            elif tier == 3 and b.isin in last_px and rng.random() < 0.3:
                rows.append((d, b.isin, np.nan, np.nan, last_px[b.isin], 0.0))  # bayat son fiyat
        for b in extra:
            if b.issue_date <= d:
                p = 100 + rng.normal(0, 0.3)
                rows.append((d, b.isin, p - 0.1, p + 0.1, p, 1e7))

    static = pd.DataFrame([{"isin": b.isin, "name": b.name, "coupon": b.coupon, "freq": b.freq,
                            "maturity": b.maturity, "issue_date": b.issue_date, "kind": b.kind,
                            "amt_out": amt_out.get(b.isin, np.nan) * 1e6} for b in bonds + extra])
    quotes = pd.DataFrame(rows, columns=["date", "isin", "bid", "ask", "last", "volume"])
    anchor = pd.DataFrame({"date": list(anchors.keys()), "rate": list(anchors.values())})
    truth = pd.DataFrame(truth, columns=["date", "isin", "s_true_bp", "tier", "y_true"])
    events = pd.DataFrame(ev_rows, columns=["date", "isin", "type", "amount_mn", "yield_pct", "note"])
    if len(events):
        events = events.sort_values("date").reset_index(drop=True)
    return static, quotes, anchor, events, {"truth": truth, "curves": curves, "tiers": tiers, "mu": mu,
                                            "purchases": purchases}
