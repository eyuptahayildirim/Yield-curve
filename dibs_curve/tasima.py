"""Fonlama maliyetine göre taşıma (carry) ve kayma (roll-down) analizi.

Pozisyon: 100 nominal seri valörde kirli fiyattan alınır, gecelik repo ile fonlanır ve H gün tutulur.
Fonlama = TLREF (ya da politika faizi / sabit oran) ± spread, basit gecelik faiz, her gün yenilenir:
borç H gün sonunda kirli × (1 + f/365)^H olur. Ufuk içinde ödenen kupon/itfa borcu azaltır (fonlama
faiziyle ufka taşınır).

* taşıma (TL): getiri değişmezse ufuk sonundaki kâr/zarar
* kayma (TL): eğri bugünkü şekliyle kalır, seri vadesi kısaldıkça eğri üzerinde kayar (eğriye spread'i sabit)
* başabaş (bp): ufuk sonunda getiri bugünkünden ne kadar yükselirse kâr/zarar sıfır olur.
  + ise fonlamaya göre ucuz (pozitif taşıma), − ise pahalı (getirinin en az o kadar düşmesi gerekir).
* toplam avantaj (bp): kayma dahil başabaş + modelin rich/cheap avantajı (eğriye göre ucuzluk).

Aynı hesap hem Excel raporunda (Fonlama_Taşıma sayfası, ayarlardaki spread ve ufukla) hem panelde
(Fonlama sayfası; spread ve ufuk anında değiştirilir) kullanılır.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .bonds import mod_duration, price_from_yield, yield_from_price

BASES = {"tlref": "TLREF", "politika": "Politika faizi", "sabit": "Sabit oran"}


def _yield(days, amts, p, guess=0.35):
    return yield_from_price(np.asarray(days, float) / 365.0, np.asarray(amts, float), float(p), guess)


def _price(days, amts, y):
    return price_from_yield(np.asarray(days, float) / 365.0, np.asarray(amts, float), float(y))


def one_bond(days, amts, p0, dfun, f, H) -> dict:
    """Tek seri. days: valörden nakit akışlarına gün; amts: tutarlar (100 nominal); p0: kirli fiyat;
    dfun(gün) -> iskonto faktörü (fiyatlama eğrisi); f: basit gecelik fonlama (ondalık); H: ufuk (gün)."""
    days = np.asarray(days, dtype=float)
    amts = np.asarray(amts, dtype=float)
    nan = np.nan
    out = {"getiri": nan, "taşıma": nan, "kayma": nan, "başabaş_bp": nan, "başabaş_kayma_bp": nan,
           "kayma_getiri_bp": nan, "dmod": nan, "not": "", "kalan_dmod": nan}
    if not len(days) or not np.isfinite(p0) or p0 <= 0:
        return out
    y0 = _yield(days, amts, p0)
    out["getiri"] = y0
    out["dmod"] = mod_duration(days / 365.0, amts, y0)
    g = lambda d: (1.0 + f / 365.0) ** d  # noqa: E731
    paid = days <= H
    fv_c = float(np.sum(amts[paid] * g(H - days[paid])))
    cost = p0 * g(H)
    rd, ra = days[~paid] - H, amts[~paid]
    if not len(rd):  # ufuk içinde itfa: nakit ufka kadar fonlama faiziyle değerlenir
        out["taşıma"] = fv_c - cost
        out["kayma"] = 0.0
        out["not"] = "ufuk içinde itfa"
        return out
    p_same = _price(rd, ra, y0)
    p_fwd = cost - fv_c
    y_fwd = _yield(rd, ra, p_fwd, y0) if p_fwd > 0 else nan
    pm0 = float(np.sum(amts * dfun(days)))
    pmh = float(np.sum(ra * dfun(rd)))
    ym0, ymh = _yield(days, amts, pm0, y0), _yield(rd, ra, pmh, y0)
    y_roll = ymh + (y0 - ym0)
    p_roll = _price(rd, ra, y_roll)
    out.update({"taşıma": p_same + fv_c - cost, "kayma": p_roll - p_same,
                "başabaş_bp": (y_fwd - y0) * 1e4, "başabaş_kayma_bp": (y_fwd - y_roll) * 1e4,
                "kayma_getiri_bp": (y0 - y_roll) * 1e4,
                "kalan_dmod": mod_duration(rd / 365.0, ra, y0)})
    return out


def annual_bp(pnl, p0, H) -> float:
    """Ufuk K/Z'sini (100 nominal) kirli fiyata göre yıllık bp'ye çevirir: fonlama üstü yıllık getiri.
    Vadeler arasında kıyaslanabilir; kısa bonolarda getiri cinsinden başabaş bp'nin şişmesini önler."""
    if not np.isfinite(pnl) or not np.isfinite(p0) or p0 <= 0 or H <= 0:
        return np.nan
    return pnl / p0 * 365.0 / H * 1e4


def funding_simple(anchor_pct, policy_pct, spread_bp: float, base: str = "tlref", rate_pct=None) -> float | None:
    """Basit gecelik fonlama oranı (ondalık)."""
    if base == "sabit":
        b = rate_pct
    elif base == "politika":
        b = policy_pct
    else:
        b = anchor_pct
    if b is None or not np.isfinite(float(b)):
        return None
    return float(b) / 100.0 + float(spread_bp or 0.0) / 1e4


# ---------------------------------------------------------------- girdiler (run_all) ve hesap (panel + rapor)
def build_inputs(hist, rc: pd.DataFrame | None, cfg) -> dict:
    """Paneldeki anlık hesap için JSON'a yazılabilir girdiler: valör, TLREF, eğri (ln DF ızgarası), seriler."""
    asof = hist.asof
    snap, pc = hist.snaps[asof], hist.pc[asof]
    kd = hist.kf.get(asof)
    max_d = 30
    series = []
    rcx = rc if isinstance(rc, pd.DataFrame) else pd.DataFrame()
    for i, b in enumerate(snap.bonds):
        t, a = snap.block.per_bond[i]
        d = np.round(np.asarray(t) * 365.0).astype(int)
        max_d = max(max_d, int(d.max()))
        if np.isfinite(snap.dirty_mid[i]):
            p0, src = float(snap.dirty_mid[i]), "piyasa"
        else:
            p0, src = float(np.sum(a * pc.curve.df(t))), "model (kotasyon yok)"
        r = rcx.loc[b.isin] if b.isin in rcx.index else None
        edge = r.get("gösterge_spread_avantaj_bp") if r is not None else None
        hl = r.get("gösterge_spread_yarı_ömür_gün") if r is not None else None
        series.append({"isin": b.isin, "kimlik": cfg.ident(b.isin), "ad": b.name, "tür": b.kind,
                       "vade": b.maturity.date().isoformat(), "gun": [int(x) for x in d],
                       "akis": [round(float(x), 6) for x in a], "kirli": round(p0, 6),
                       "isl_faiz": round(float(snap.accrued[i]), 6), "fiyat_kaynagi": src,
                       "makas_bp": None if not np.isfinite(snap.ba_bp[i]) else round(float(snap.ba_bp[i]), 2),
                       "avantaj_bp": None if edge is None or not np.isfinite(edge) else round(float(edge), 2),
                       "sinyal": (r.get("sinyal") if r is not None else "") or "",
                       "yari_omur_gun": None if hl is None or not np.isfinite(hl) else round(float(hl), 1),
                       "gosterge": bool(snap.benchmark[i])})
    grid = np.arange(0, max_d + 2)
    curve = kd.state.curve if (kd is not None and getattr(cfg, "carry_curve", "pc") == "kf") else pc.curve
    ln = np.log(curve.df(np.maximum(grid, 1e-9) / 365.0))
    ln[0] = 0.0
    anchor = 100 * 365 * np.expm1(snap.anchor_cont / 365) if snap.anchor_cont is not None else None
    return {"valör": snap.settle.date().isoformat(), "fiyat_günü": pd.Timestamp(asof).date().isoformat(),
            "tlref_pct": None if anchor is None else round(float(anchor), 6),
            "politika_pct": getattr(cfg, "policy_rate_pct", None),
            "ppk": [pd.Timestamp(x).date().isoformat() for x in cfg.ppk_dates],
            "varsayılan": {"spread_bp": float(getattr(cfg, "funding_spread_bp", 0.0) or 0.0),
                           "ufuk_gun": int(cfg.carry_horizon_days), "taban": "tlref",
                           "model": getattr(cfg, "tahmin_model", "otomatik"),
                           "spread_donus": bool(getattr(cfg, "portfoy_spread_donus", True))},
            "egri": {"gun": [int(x) for x in grid], "lnDF": [round(float(x), 9) for x in ln]},
            "seriler": series}


def horizon_business_days(valor: str, H: int) -> int:
    """Valörden H takvim günü sonrasına kadar iş günü sayısı (tahmin ufku iş günüyle ölçülür)."""
    try:
        from .takvim import get_calendar

        cal = get_calendar()
        v = pd.Timestamp(valor)
        days = pd.date_range(v + pd.Timedelta(days=1), v + pd.Timedelta(days=int(H)), freq="D")
        return max(1, int(sum(cal.is_business_day(d) for d in days)))
    except Exception:
        return max(1, int(round(H * 252 / 365)))


def expected_parts(s: dict, r: dict, H: int, h_biz: int, tahmin: dict | None, model: str | None,
                   spread_donus: bool = True) -> dict:
    """Beklenen ufuk K/Z bileşenleri (100 nominal): eğri hareketi (tahmin modeli) + spread'in kapanması.
    Taşıma ve kayma 'eğri olduğu gibi kalırsa' hesabıdır; bu ikisi 'eğri tahmin edildiği gibi giderse'."""
    from . import tahmin as TH

    p0, kd = float(s["kirli"]), r.get("kalan_dmod", np.nan)
    kd = kd if np.isfinite(kd) else 0.0
    ttm_h = max(max(s["gun"]) - H, 1) / 365.0
    dy, sd, m = TH.expected_change(tahmin, ttm_h, h_biz, model)
    curve_pnl = -p0 * kd * dy / 1e4
    edge, hl = s.get("avantaj_bp"), s.get("yari_omur_gun")
    close_bp = 0.0
    if spread_donus and edge is not None and np.isfinite(edge) and hl is not None and np.isfinite(hl) and hl > 0:
        # temkinli: yarı ömür en az 5 iş günü, kapanış en çok ±75 bp (veri hatası tek başına öneri üretmesin)
        close_bp = float(edge) * (1.0 - 0.5 ** (h_biz / float(np.clip(hl, 5.0, 250.0))))
        close_bp = float(np.clip(close_bp, -75.0, 75.0))
    spread_pnl = p0 * kd * close_bp / 1e4
    return {"model": m, "dy_bp": dy, "sd_bp": sd, "eğri": curve_pnl, "spread": spread_pnl, "kapanış_bp": close_bp,
            "risk": p0 * kd * sd / 1e4 if np.isfinite(sd) else np.nan}


def analyze(inp: dict, spread_bp: float | None = None, horizon_days: int | None = None, base: str = "tlref",
            rate_pct: float | None = None, tahmin: dict | None = None,
            model: str | None = None) -> tuple[dict, pd.DataFrame]:
    dv = inp.get("varsayılan", {})
    model = model or dv.get("model", "otomatik")
    spread_donus = bool(dv.get("spread_donus", True))
    spread_bp = float(dv.get("spread_bp", 0.0) if spread_bp is None else spread_bp)
    H = int(dv.get("ufuk_gun", 30) if horizon_days is None else horizon_days)
    H = max(H, 1)
    f = funding_simple(inp.get("tlref_pct"), inp.get("politika_pct"), spread_bp, base, rate_pct)
    if f is None:
        raise ValueError(f"{BASES.get(base, base)} değeri yok — Ayarlar'dan girin ya da başka taban seçin")
    grid = np.asarray(inp["egri"]["gun"], dtype=float)
    ln = np.asarray(inp["egri"]["lnDF"], dtype=float)
    slope = (ln[-1] - ln[-2]) if len(ln) > 1 else 0.0

    def dfun(d):
        d = np.asarray(d, dtype=float)
        return np.exp(np.where(d <= grid[-1], np.interp(d, grid, ln), ln[-1] + slope * (d - grid[-1])))

    f_comp = (1.0 + f / 365.0) ** 365 - 1.0
    h_biz = horizon_business_days(inp["valör"], H)
    used_model = "RY"
    rows = []
    for s in inp["seriler"]:
        r = one_bond(s["gun"], s["akis"], s["kirli"], dfun, f, H)
        y0 = r["getiri"]
        be = r["başabaş_kayma_bp"]
        edge = s.get("avantaj_bp")
        mk = s.get("makas_bp")
        neutral = max((mk or 0) / 2.0, 2.0)
        if r["not"] == "ufuk içinde itfa" or (np.isfinite(r["kalan_dmod"]) and r["kalan_dmod"] < 0.15):
            durum = "UCUZ" if (r["taşıma"] + np.nan_to_num(r["kayma"])) > 0 else "PAHALI"
        elif not np.isfinite(be):
            durum = ""
        elif abs(be) < neutral:
            durum = "NÖTR"
        else:
            durum = "UCUZ" if be > 0 else "PAHALI"
        short = np.isfinite(r["kalan_dmod"]) and r["kalan_dmod"] < 0.15
        tot = r["taşıma"] + (r["kayma"] if np.isfinite(r["kayma"]) else 0.0)
        ex = expected_parts(s, r, H, h_biz, tahmin, model, spread_donus)
        used_model = ex["model"]
        exp_tot = tot + ex["eğri"] + ex["spread"]
        cost = s["kirli"] * (r["dmod"] if np.isfinite(r["dmod"]) else 0.0) * max((mk or 0) / 2.0, 1.0) / 1e4
        bek = "NÖTR" if abs(exp_tot) <= cost else ("UCUZ" if exp_tot > 0 else "PAHALI")
        yorum = ""
        if durum == "PAHALI" and bek == "UCUZ":
            yorum = "fonlamaya göre pahalı ama beklenen getiri düşüşü/spread kapanışı taşıma zararını karşılıyor"
        elif durum == "UCUZ" and bek == "PAHALI":
            yorum = "taşıma pozitif ama beklenen getiri yükselişi bunu siliyor"
        rows.append({
            "isin": s["isin"], "kimlik": s["kimlik"], "vadeye_yıl": round(max(s["gun"]) / 365.0, 2),
            "taşıma_kayma_yıllık_bp": annual_bp(tot, s["kirli"], H),
            "getiri_%": None if not np.isfinite(y0) else y0 * 100,
            "getiri_eksi_fonlama_bp": None if not np.isfinite(y0) else (y0 - f_comp) * 1e4,
            "taşıma_TL_1mn": r["taşıma"] * 1e4, "kayma_TL_1mn": r["kayma"] * 1e4,
            "toplam_TL_1mn": (r["taşıma"] + r["kayma"]) * 1e4 if np.isfinite(r["kayma"]) else r["taşıma"] * 1e4,
            "başabaş_bp": np.nan if short else r["başabaş_bp"], "başabaş_kayma_dahil_bp": np.nan if short else be,
            "model_avantaj_bp": edge,
            "toplam_avantaj_bp": (be + edge) if (edge is not None and np.isfinite(be)) else be,
            "fonlamaya_göre": durum, "makas_bp": mk, "fiyat": s.get("fiyat_kaynagi", ""),
            "sinyal": s.get("sinyal", ""), "gösterge": s.get("gosterge", False),
            "beklenen_eğri_bp": ex["dy_bp"], "spread_kapanışı_bp": ex["kapanış_bp"],
            "beklenen_eğri_TL_1mn": ex["eğri"] * 1e4, "spread_kapanışı_TL_1mn": ex["spread"] * 1e4,
            "beklenen_toplam_TL_1mn": exp_tot * 1e4, "beklenen_yıllık_bp": annual_bp(exp_tot, s["kirli"], H),
            "risk_1σ_TL_1mn": ex["risk"] * 1e4 if np.isfinite(ex["risk"]) else np.nan,
            "beklentiye_göre": bek, "yorum": yorum,
            "kalan_dmod": r["kalan_dmod"], "dmod": r["dmod"], "kirli": s["kirli"],
            "not": r["not"] or ("kısa vade: başabaş bp anlamsız, yıllık bp/TL'ye bakın" if short else ""),
        })
    df = pd.DataFrame(rows).sort_values("vadeye_yıl").reset_index(drop=True)
    valor = pd.Timestamp(inp["valör"])
    pos = int((df["fonlamaya_göre"] == "UCUZ").sum())
    summary = {
        "taban": BASES.get(base, base), "taban_pct": (rate_pct if base == "sabit" else
                                                       inp.get("politika_pct") if base == "politika" else inp.get("tlref_pct")),
        "spread_bp": spread_bp, "fonlama_basit_pct": f * 100, "fonlama_bileşik_pct": f_comp * 100,
        "ufuk_gun": H, "ufuk_sonu": (valor + pd.Timedelta(days=H)).date().isoformat(), "valör": inp["valör"],
        "ucuz": pos, "pahalı": int((df["fonlamaya_göre"] == "PAHALI").sum()),
        "nötr": int((df["fonlamaya_göre"] == "NÖTR").sum()), "seri": int(len(df)),
        "TL_1mn_toplam_ortalama": float(np.nanmean(df["toplam_TL_1mn"])) if len(df) else None,
        "ufuk_iş_günü": h_biz, "tahmin_modeli": used_model,
        "tahmin_modeli_adı": __import__("dibs_curve.tahmin", fromlist=["x"]).MODEL_NAMES.get(used_model, used_model),
        "model_seçimi": model, "spread_dönüşü": spread_donus,
        "beklentiye_göre_ucuz": int((df["beklentiye_göre"] == "UCUZ").sum()),
        "beklentiye_göre_pahalı": int((df["beklentiye_göre"] == "PAHALI").sum()),
        "pahalı_ama_alınabilir": int(((df["fonlamaya_göre"] == "PAHALI") & (df["beklentiye_göre"] == "UCUZ")).sum()),
    }
    if tahmin:
        from . import tahmin as TH

        _, bucket = TH.pick_model(tahmin, h_biz, model)
        sec = tahmin.get("secim", {}).get(str(bucket), {})
        summary.update({"tahmin_ufku_dilimi": bucket, "seçilen_beceri_%": sec.get("beceri_%"),
                        "tahmin_tarihi": tahmin.get("tarih")})
    return summary, df


def for_snapshot(snap, curve, cfg) -> pd.DataFrame:
    """Rapor (RichCheap) için: ayarlardaki fonlamayla (TLREF + funding_spread_bp ya da funding_rate_pct)."""
    H = int(cfg.carry_horizon_days)
    anchor = 100 * 365 * np.expm1(snap.anchor_cont / 365) if snap.anchor_cont is not None else None
    if getattr(cfg, "funding_rate_pct", None) is not None:
        f = cfg.funding_rate_pct / 100.0
    elif anchor is not None:
        f = anchor / 100.0 + float(getattr(cfg, "funding_spread_bp", 0.0) or 0.0) / 1e4
    else:
        f = 365 * np.expm1(float(curve.fwd(np.array([1 / 365]))[0]) / 365)
    dfun = lambda d: curve.df(np.asarray(d, float) / 365.0)  # noqa: E731
    rows = []
    for i, b in enumerate(snap.bonds):
        t, a = snap.block.per_bond[i]
        d = np.round(np.asarray(t) * 365.0)
        p0 = snap.dirty_mid[i] if np.isfinite(snap.dirty_mid[i]) else float(np.sum(a * curve.df(t)))
        r = one_bond(d, a, p0, dfun, f, H)
        tot = r["taşıma"] + np.nan_to_num(r["kayma"])
        rows.append((b.isin, r["başabaş_bp"], r["kayma_getiri_bp"], r["başabaş_kayma_bp"], r["taşıma"] * 1e4,
                     r["kayma"] * 1e4, r["kayma_getiri_bp"], annual_bp(tot, p0, H)))
    return pd.DataFrame(rows, columns=["isin", "carry_bp", "roll_bp", "carry_roll_bp", "carry_TL_1mn",
                                       "roll_TL_1mn", "roll_getiri_degisimi_bp",
                                       "taşıma_kayma_yıllık_bp"]).set_index("isin")
