"""Trading analitiği: rich/cheap, likit olmayan seri fiyatı, KRD, carry & roll-down, belirsizlik."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bonds import mod_duration, price_from_yield, yield_from_price
from .config import Config
from .curves import DiscountCurve, FitResult
from .data import Snapshot
from .pipeline import History


# ====================================================================== yardımcılar
def ewma_last(s: pd.Series, halflife_days: float) -> float:
    s = s.dropna()
    if s.empty:
        return np.nan
    return float(s.ewm(halflife=pd.Timedelta(days=halflife_days), times=s.index).mean().iloc[-1])


def ar1_halflife(s: pd.Series) -> float:
    """Sapmanın kendi ortalamasına dönüş yarı ömrü (gözlem/gün)."""
    s = s.dropna()
    if len(s) < 20:
        return np.nan
    x, y = s.values[:-1], np.diff(s.values)
    X = np.column_stack([np.ones_like(x), x])
    beta = np.linalg.lstsq(X, y, rcond=None)[0][1]
    if beta >= 0 or beta <= -1:
        return np.inf if beta >= 0 else 0.5
    return float(-np.log(2) / np.log(1 + beta))


def regime_cut(hist: History, ser: pd.Series, isin: str, asof) -> pd.Series:
    """REJIM olayı varsa serinin geçmişini o tarihten başlat."""
    if hist.events is None or hist.events.empty:
        return ser
    start = hist.events.regime_start(asof, isin)
    return ser if start is None else ser[ser.index >= start]


def after_tax_yield(t: np.ndarray, a: np.ndarray, dirty: float, clean: float, coupon_per_period: float,
                    tax_pct: float) -> float:
    """Bireysel yatırımcı için yaklaşık vergi sonrası getiri: kupon ve itfa kazancı (100-temiz) stopajlı."""
    if tax_pct <= 0 or not np.isfinite(dirty):
        return yield_from_price(t, a, dirty) if np.isfinite(dirty) else np.nan
    tau = tax_pct / 100.0
    a2 = a.copy()
    a2 -= tau * np.minimum(a2, coupon_per_period)  # kuponlar
    a2[-1] -= tau * max(100.0 - clean, 0.0)  # itfa kazancı
    return yield_from_price(t, a2, dirty)


def kf_scale(hist: History, lookback: int = 120) -> float:
    """İnovasyonlardan varyans ölçek düzeltmesi: E[u²] (1'e yakınsa filtre kalibre)."""
    if not hist.kf:
        return 1.0
    L = hist.long
    L = L[L["date"].isin(hist.dates[-lookback:]) & L["good"] & L["kf_innov_bp"].notna()]
    if len(L) < 30:
        return 1.0
    u2 = (L["kf_innov_bp"] / L["kf_innov_sd_bp"]) ** 2
    u2 = u2.clip(upper=u2.quantile(0.99))  # aşırı uçları kırp
    return float(max(u2.mean(), 0.25))


def kf_calibration(hist: History, lookback: int = 120) -> pd.DataFrame:
    """Bir gün önceden tahmin (inovasyon) bantlarının gerçekleşen kapsama oranı."""
    if not hist.kf:
        return pd.DataFrame()
    L = hist.long
    L = L[L["date"].isin(hist.dates[-lookback:]) & L["good"] & L["kf_innov_bp"].notna()]
    u = (L["kf_innov_bp"] / L["kf_innov_sd_bp"]).abs()
    c = kf_scale(hist, lookback)
    rows = []
    for nom, zq in [(0.50, 0.674), (0.68, 1.0), (0.90, 1.645), (0.95, 1.96)]:
        rows.append({"nominal_kapsama": nom, "gerçekleşen_ham": float((u <= zq).mean()),
                     "gerçekleşen_ölçekli": float((u <= zq * np.sqrt(c)).mean()), "gözlem": int(len(u))})
    out = pd.DataFrame(rows).set_index("nominal_kapsama")
    out["varyans_ölçeği"] = c
    return out


def spread_panel(hist: History) -> pd.DataFrame:
    """Piyasa getirisi - fiyatlama eğrisi model getirisi (bp), sadece iyi kotasyonlarda."""
    L = hist.long
    s = (L["y_mkt"] - L["y_pc"]) * 1e4
    s = s.where(L["good"] & (s.abs() <= hist.cfg.resid_clip_bp))  # kötü gün / veri hatası istatistiğe girmez
    return L.assign(s=s).pivot(index="date", columns="isin", values="s").sort_index()


def residual_panel(hist: History, col: str = "y_fv") -> pd.DataFrame:
    """Piyasa getirisi - adil değer getirisi (bp); + = ucuz, - = pahalı."""
    L = hist.long
    r = (L["y_mkt"] - L[col]) * 1e4
    r = r.where(L["good"] & (r.abs() <= hist.cfg.resid_clip_bp))
    return L.assign(r=r).pivot(index="date", columns="isin", values="r").sort_index()


# ====================================================================== KRD
def key_rate_dv01(snap: Snapshot, curve: DiscountCurve, cfg: Config) -> pd.DataFrame:
    """1 milyon TL nominal başına, sıfır faizde +1bp üçgen şokla fiyat kaybı (TL)."""
    T = np.array(cfg.krd_tenors, dtype=float)
    base = snap.block.price(curve.df)
    out = np.zeros((snap.block.n, len(T)))
    for k in range(len(T)):
        e = np.zeros(len(T))
        e[k] = 1.0

        def dfb(t, e=e):
            return curve.df(t) * np.exp(-1e-4 * np.interp(t, T, e) * t)

        out[:, k] = -(snap.block.price(dfb) - base) * 1e4
    cols = [f"{t:g}Y" for t in T]
    df = pd.DataFrame(out, columns=cols, index=snap.isins)
    df["Toplam"] = df.sum(axis=1)
    return df


# ====================================================================== carry & roll
def carry_roll(snap: Snapshot, pc: FitResult, cfg: Config) -> pd.DataFrame:
    h = cfg.carry_horizon_days / 365.0
    if cfg.funding_rate_pct is not None:
        fund_c = np.log1p(cfg.funding_rate_pct / 100.0)
    elif snap.anchor_cont is not None:
        fund_c = snap.anchor_cont
    else:
        fund_c = float(pc.curve.fwd(np.array([1 / 365]))[0])
    rows = []
    for i, b in enumerate(snap.bonds):
        t, a = snap.block.per_bond[i]
        y_m = snap.y_mid[i] if np.isfinite(snap.y_mid[i]) else pc.y_model[i]
        if not np.isfinite(y_m) or t[-1] <= h:
            rows.append((b.isin, np.nan, np.nan, np.nan, np.nan, np.nan, np.nan))
            continue
        s = y_m - pc.y_model[i]
        p0 = price_from_yield(t, a, y_m)
        paid = t <= h
        c_paid = a[paid].sum()
        t2, a2 = t[~paid] - h, a[~paid]
        p_h_curve = float(np.sum(a2 * pc.curve.df(t2)))
        y_h = yield_from_price(t2, a2, p_h_curve, y_m) + s
        p_same = price_from_yield(t2, a2, y_m)
        p_roll = price_from_yield(t2, a2, y_h)
        fund = p0 * np.expm1(fund_c * h)
        carry = p_same + c_paid - p0 - fund
        roll = p_roll - p_same
        dmod = snap.dmod[i] if np.isfinite(snap.dmod[i]) else mod_duration(t, a, y_m)
        den = p0 * dmod / 1e4
        rows.append((b.isin, carry / den, roll / den, (carry + roll) / den,
                     carry * 1e4, roll * 1e4, (y_m - y_h) * 1e4))
    return pd.DataFrame(rows, columns=["isin", "carry_bp", "roll_bp", "carry_roll_bp", "carry_TL_1mn",
                                       "roll_TL_1mn", "roll_getiri_degisimi_bp"]).set_index("isin")


# ====================================================================== rich / cheap
SIGNAL_COLS = {"pc": "y_pc", "fv": "y_fv", "sv": "y_sv", "kf": "y_kf"}


def _zstats(hist_obs: pd.Series, today: float, cfg: Config):
    win = hist_obs.iloc[-cfg.z_window:]
    if len(win) >= cfg.z_min_periods:
        mu, sd = win.mean(), win.std()
    else:
        mu = sd = np.nan
    z = (today - mu) / sd if np.isfinite(sd) and sd > 0 else np.nan
    return mu, sd, z, today - mu, ar1_halflife(hist_obs.iloc[-120:])


def rich_cheap(hist: History, asof=None) -> pd.DataFrame:
    """İki ölçü yan yana:
    * gösterge_spread : piyasa - fiyatlama eğrisi (göstergelerden kurulan, hedge'lenebilir)
    * adil_sapma      : piyasa - adil değer eğrisi (pürüzsüz)
    Sinyal, cfg.signal_source'a göre üretilir.
    """
    cfg = hist.cfg
    asof = asof or hist.asof
    keys = [k for k in SIGNAL_COLS if k != "kf" or hist.kf]
    panels = {k: residual_panel(hist, SIGNAL_COLS[k]).loc[:asof] for k in keys}
    snap, pc, fv = hist.snaps[asof], hist.pc[asof], hist.fv[asof]
    kd = hist.kf.get(asof)
    scale = np.sqrt(kf_scale(hist)) if kd is not None else 1.0
    cr = carry_roll(snap, pc, cfg)
    blocks = hist.events.signal_blocks(asof) if hist.events is not None else {}
    cum = hist.events.cum_purchases(asof) if hist.events is not None else pd.Series(dtype=float)
    rows = []
    for i, b in enumerate(snap.bonds):
        row = {
            "isin": b.isin, "ad": b.name, "vade": b.maturity.date(),
            "vadeye_yil": round((b.maturity - snap.settle).days / 365.0, 2),
            "tür": b.kind, "gösterge": bool(snap.benchmark[i]),
            "alış": snap.bid[i], "satış": snap.ask[i], "piyasa_getiri_%": snap.y_mid[i] * 100,
            "makas_bp": snap.ba_bp[i], "iyi_kotasyon": bool(snap.good[i]),
            "fiyatlama_eğrisi_getiri_%": pc.y_model[i] * 100, "adil_değer_getiri_%": fv.y_model[i] * 100,
        }
        stats = {}
        models = {"pc": pc.y_model, "fv": fv.y_model, "sv": hist.sv[asof].y_model}
        if kd is not None:
            models["kf"] = kd.y_curve
        for key, lab in [("pc", "gösterge_spread"), ("fv", "adil_sapma"), ("sv", "svensson_sapma"),
                         ("kf", "kalman_spread")]:
            if key not in panels:
                continue
            ser = panels[key][b.isin] if b.isin in panels[key] else pd.Series(dtype=float)
            ser = regime_cut(hist, ser, b.isin, asof)
            hist_obs = ser[ser.index < asof].dropna()  # bugün hariç
            y_mod = models[key][i]
            today = (snap.y_mid[i] - y_mod) * 1e4 if snap.has_quote[i] else np.nan
            mu, sd, z, edge, hl = _zstats(hist_obs, today, cfg)
            stats[key] = (today, mu, sd, z, edge, hl)
            if key == "sv":
                row["svensson_sapma_bp"] = today
                continue
            if key == "kf":
                row["kalman_spread_bp"] = today
                continue
            row.update({f"{lab}_bp": today, f"{lab}_ort_bp": mu, f"{lab}_z": z,
                        f"{lab}_avantaj_bp": edge, f"{lab}_yarı_ömür_gün": hl})
        today, mu, sd, z, edge, hl = stats[cfg.signal_source]
        cost = snap.ba_bp[i]
        cloud = kd.sd_curve_bp[i] * scale if kd is not None else np.nan
        z_cloud = edge / np.sqrt(sd ** 2 + cloud ** 2) if np.isfinite(cloud) and np.isfinite(sd) else z
        if kd is not None:
            row.update({"kf_kalıcı_spread_bp": kd.perm_bp[i], "kf_geçici_sapma_bp": kd.dev_bp[i],
                        "kf_geçici_sapma_sd_bp": kd.dev_sd_bp[i] * scale, "bulut_σ_bp": cloud,
                        "z_bulutlu": z_cloud})
        signal, note = "", ""
        cloud_ok = (not np.isfinite(cloud)) or abs(edge) >= cfg.unc_mult * cloud
        if (snap.good[i] and np.isfinite(z) and abs(z) >= cfg.z_entry and abs(edge) >= cfg.cost_mult * cost
                and cloud_ok):
            signal = "AL (ucuz)" if edge > 0 else "SAT (pahalı)"
        if b.isin in blocks:
            direction, why = blocks[b.isin]
            note = why
            if signal.startswith(direction):
                note = f"{direction} engellendi — {why}"
                signal = ""
        if snap.event_excl is not None and snap.event_excl[i]:
            note = (note + "; " if note else "") + "bugün eğriden çıkarıldı"
        row["sinyal"] = signal
        row["olay"] = note
        bought = float(cum.get(b.isin, 0.0)) if len(cum) else 0.0
        row["TCMB_birikimli_alım_mn"] = bought
        row["serbest_dolaşım_%"] = 100 * snap.free_float[i] if snap.free_float is not None else np.nan
        t_cf, a_cf = snap.block.per_bond[i]
        row[f"vergi_sonrası_getiri_%_(stopaj%{cfg.retail_withholding_pct:g})"] = 100 * after_tax_yield(
            t_cf, a_cf, snap.dirty_mid[i], snap.clean_mid[i], b.coupon / max(b.freq, 1), cfg.retail_withholding_pct)
        rows.append(row)
    out = pd.DataFrame(rows).set_index("isin")
    return out.join(cr).sort_values("vadeye_yil")


# ====================================================================== likit olmayan fiyatlama
def illiquid_pricing(hist: History, asof=None) -> pd.DataFrame:
    """Fiyatlama eğrisi + serinin kendi spread'i (EWMA) ile adil fiyat ve yaklaşık %90 bant."""
    cfg = hist.cfg
    asof = asof or hist.asof
    S = spread_panel(hist).loc[:asof]
    snap, pc = hist.snaps[asof], hist.pc[asof]
    kd = hist.kf.get(asof)
    scale = np.sqrt(kf_scale(hist)) if kd is not None else 1.0
    rows = []
    for i, b in enumerate(snap.bonds):
        s = S[b.isin].dropna() if b.isin in S else pd.Series(dtype=float)
        s = regime_cut(hist, s, b.isin, asof)
        if len(s):
            s_hat = ewma_last(s, cfg.spread_halflife_days)
            last_d = s.index[-1]
            age = int(np.busday_count(pd.Timestamp(last_d).date(), pd.Timestamp(asof).date()))
            if len(s) >= 5:
                gaps = np.maximum(np.diff(s.index.values).astype("timedelta64[D]").astype(float), 1.0)
                sig_d = float(np.std(np.diff(s.values) / np.sqrt(gaps * 5 / 7)))
                level_sd = float(s.iloc[-60:].std())
            else:
                sig_d, level_sd = 10.0, 15.0
            band = 1.645 * np.sqrt(sig_d ** 2 * max(age, 1) + (level_sd ** 2) * 0.1)
            note = ""
        else:
            s_hat, last_d, age, band = 0.0, None, None, np.nan
            note = "spread geçmişi yok — sadece eğri"
        t, a = snap.block.per_bond[i]
        y_curve = pc.y_model[i]
        y_fair = y_curve + s_hat / 1e4
        dirty_fair = price_from_yield(t, a, y_fair)
        clean_fair = dirty_fair - snap.accrued[i]
        mkt_vs_fair = (snap.y_mid[i] - y_fair) * 1e4 if snap.has_quote[i] else np.nan
        kf_cols = {}
        if kd is not None:
            yk = kd.y_fair[i]
            kf_cols = {"kf_adil_getiri_%": yk * 100,
                       "kf_adil_temiz_fiyat": price_from_yield(t, a, yk) - snap.accrued[i],
                       "kf_bant_±bp_%90": 1.645 * kd.sd_fair_bp[i] * scale,
                       "kf_eğri_payı_σ_bp": kd.sd_curve_bp[i] * scale,
                       "kf_spread_payı_σ_bp": kd.sd_spread_bp[i] * scale,
                       "kf_piyasa_eksi_adil_bp": (snap.y_mid[i] - yk) * 1e4 if snap.has_quote[i] else np.nan}
        rows.append({
            "isin": b.isin, "ad": b.name, "vade": b.maturity.date(),
            "vadeye_yil": round((b.maturity - snap.settle).days / 365.0, 2),
            "son_iyi_kotasyon": None if last_d is None else pd.Timestamp(last_d).date(),
            "kaç_iş_günü_önce": age, "spread_tahmini_bp": s_hat,
            "eğri_getiri_%": y_curve * 100, "adil_getiri_%": y_fair * 100,
            "adil_temiz_fiyat": clean_fair, "bant_±bp_%90": band,
            "bugün_alış": snap.bid[i], "bugün_satış": snap.ask[i],
            "bugün_piyasa_getiri_%": snap.y_mid[i] * 100, "piyasa_eksi_adil_bp": mkt_vs_fair,
            "iyi_kotasyon_bugün": bool(snap.good[i]), "not": note, **kf_cols,
        })
    return pd.DataFrame(rows).set_index("isin").sort_values("vadeye_yil")


def short_basis_bp(curve, anchor_cont) -> float:
    """Kısa uç bazı: eğrinin ilk segmenti (bugün -> ilk PPK) − TLREF, basit gecelik, bp."""
    if anchor_cont is None or not hasattr(curve, "fs") or not len(curve.fs):
        return np.nan
    f0 = float(curve.fs[0])
    return float((365 * np.expm1(f0 / 365) - 365 * np.expm1(anchor_cont / 365)) * 1e4)


def curve_history(hist: History, tenors=(0.25, 1.0, 2.0, 5.0, 10.0)) -> pd.DataFrame:
    """Fiyatlama eğrisinin günlük sıfır faizleri (yıllık bileşik %). Kötü uyumlu günlerde faizler boş;
    en uzun serinin vadesinden uzun vadeler (düz forward ile uzatma) de boş bırakılır."""
    rows = []
    for d in hist.dates:
        c = hist.pc[d].curve
        snap = hist.snaps[d]
        ok = hist.quality.get(d, {}).get("ok", True)
        max_t = max((b.maturity - snap.settle).days / 365.0 for b in snap.bonds)
        T = np.array(tenors)
        z = np.where(ok & (T <= max_t + 0.25), c.zero_annual(T) * 100, np.nan)
        anc = 100 * 365 * np.expm1(snap.anchor_cont / 365) if snap.anchor_cont is not None else np.nan
        rows.append([d, anc, short_basis_bp(c, snap.anchor_cont) if ok else np.nan, ok,
                     hist.pc[d].rmse_bp, hist.fv[d].rmse_bp, hist.sv[d].rmse_bp] + list(z))
    cols = ["tarih", "çıpa_gecelik_%", "kısa_uç_bazı_bp", "uyum_iyi", "RMSE_fiyatlama_bp", "RMSE_adil_bp",
            "RMSE_svensson_bp"] + [f"sıfır_{t:g}Y_%" for t in tenors]
    return pd.DataFrame(rows, columns=cols)


def quality_table(hist: History) -> pd.DataFrame:
    """Günlük uyum kalitesi: kötü günler, ayıklanan kaba veri hataları, eğriden en çok sapan seriler."""
    rows = []
    for d, q in hist.quality.items():
        rows.append({"tarih": pd.Timestamp(d).date(), "durum": "İYİ" if q["ok"] else "KÖTÜ", "neden": q["neden"],
                     "RMSE_bp": round(q["rmse_bp"], 1), "kullanılan_seri": q["kullanılan"],
                     "ayıklanan_veri_hatası": q["ayıklanan"], "en_çok_sapan_3_seri": q["en_kötü"]})
    df = pd.DataFrame(rows)
    if len(df):  # önce kötü günler ve veri hatası olanlar, sonra en yeni
        df["_s"] = (df["durum"] == "KÖTÜ").astype(int) * 2 + (df["ayıklanan_veri_hatası"] != "").astype(int)
        df = df.sort_values(["_s", "tarih"], ascending=[False, False]).drop(columns="_s")
    return df


def curve_table(hist: History, asof=None, tenors=None) -> pd.DataFrame:
    asof = asof or hist.asof
    tenors = np.array(tenors or [1 / 12, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    pc, fv, sv = hist.pc[asof].curve, hist.fv[asof].curve, hist.sv[asof].curve
    return pd.DataFrame({
        "vade_yıl": tenors,
        "fiyatlama_sıfır_%": pc.zero_annual(tenors) * 100,
        "fiyatlama_par_%": pc.par_yield_annual(tenors) * 100,
        "fiyatlama_anlık_forward_%(sürekli)": pc.fwd(tenors) * 100,
        "adil_değer_sıfır_%": fv.zero_annual(tenors) * 100,
        "adil_değer_par_%": fv.par_yield_annual(tenors) * 100,
        "svensson_sıfır_%": sv.zero_annual(tenors) * 100,
        "svensson_par_%": sv.par_yield_annual(tenors) * 100,
        "fiyatlama_eksi_adil_par_bp": (pc.par_yield_annual(tenors) - fv.par_yield_annual(tenors)) * 1e4,
    })


def ppk_path(hist: History, asof=None) -> pd.DataFrame:
    """Fiyatlama eğrisinin ima ettiği PPK sonrası gecelik forward'lar."""
    asof = asof or hist.asof
    pc = hist.pc[asof].curve
    snap = hist.snaps[asof]
    rows = []
    for d_dec, d_eff in zip(hist.cfg.ppk_dates, hist.cfg.ppk_effective()):
        t = (d_eff - snap.settle).days / 365.0
        if t <= 0:
            continue
        f_before = float(pc.fwd(np.array([max(t - 1e-6, 0)]))[0])
        f_after = float(pc.fwd(np.array([t + 1e-6]))[0])
        rows.append({"PPK_karar": pd.Timestamp(d_dec).date(),
                     "öncesi_gecelik_%(basit)": 100 * 365 * np.expm1(f_before / 365),
                     "sonrası_gecelik_%(basit)": 100 * 365 * np.expm1(f_after / 365),
                     "ima_edilen_değişim_bp": (365 * np.expm1(f_after / 365) - 365 * np.expm1(f_before / 365)) * 1e4})
    return pd.DataFrame(rows)


# ====================================================================== belirsizlik (Kalman bulutu)
def uncertainty_curve_table(hist: History, asof=None, n: int = 400, tenors=None) -> pd.DataFrame:
    asof = asof or hist.asof
    kd = hist.kf.get(asof)
    if kd is None:
        return pd.DataFrame()
    tenors = np.array(tenors or [1 / 12, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    c = np.sqrt(kf_scale(hist))
    curves = hist.kalman.sample_curves(kd, n=n)
    Z = np.array([cv.zero_annual(tenors) for cv in curves]) * 100
    F = np.array([100 * 365 * np.expm1(cv.fwd(tenors) / 365) for cv in curves])
    zc = kd.state.curve.zero_annual(tenors) * 100
    fc = 100 * 365 * np.expm1(kd.state.curve.fwd(tenors) / 365)
    zs = Z.std(0) * c
    fs = F.std(0) * c
    return pd.DataFrame({
        "vade_yıl": tenors, "sıfır_%": zc, "sıfır_σ_bp": zs * 100,
        "sıfır_%5": zc - 1.645 * zs, "sıfır_%95": zc + 1.645 * zs,
        "gecelik_forward_%": fc, "forward_σ_bp": fs * 100,
        "forward_%5": fc - 1.645 * fs, "forward_%95": fc + 1.645 * fs,
    }).set_index("vade_yıl")
