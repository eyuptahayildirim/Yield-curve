"""Portföy (stok) analizi ve basit al/sat önerileri.

Girdi: portfoy.csv — her satırda ISIN (ya da BOND.xlsx'teki Bloomberg kimliği) ve nominal TL.
Panelde Portföy sayfasından girilir/yapıştırılır.

Her pozisyon için, son eğri çalıştırmasının verisiyle ve panelde seçilen fonlama/ufuk/model ile:
* piyasa değeri (kirli), ağırlık, DV01 (TL/bp), süre
* ufuk K/Z beklentisi: taşıma + kayma (eğri olduğu gibi kalırsa) + eğri hareketi (tahmin modeli;
  model geri testte rastgele yürüyüşü geçemiyorsa 0) + spread kapanışı (eğriye göre ucuz/pahalı serinin
  yarı ömürle eğriye dönmesi)
* öneri: beklenen K/Z işlem maliyetini (yarım makas × süre) aşıyorsa ARTIR, eksi yönde aşıyorsa AZALT
  (model sinyali de SAT ise SAT), arada TUT
* takas fikri: elde tutulan seriyi benzer vadede, DV01'i aynı tutarak (faiz riski değişmeden) beklentisi
  daha iyi bir seriyle değiştirmek; iki bacağın yarım makasları düşüldükten sonra yıllık en az
  portfoy_islem_min_bp kazanç
* portföy riski: geçmiş günlük par getiri değişimleriyle (Eğri tahmini sayfasının serileri) tarihsel
  senaryo VaR %95 (1 gün ve ufuk)

Bu bir karar destek aracıdır: limitler, likidite derinliği, muhasebe sınıfı (AFS/HTM) ve pozisyonun
nedeni model dışındadır.
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "portfoy.csv"
COLS = ["isin", "nominal_TL"]
BUCKETS = [(0, 1, "0-1Y"), (1, 2, "1-2Y"), (2, 3, "2-3Y"), (3, 5, "3-5Y"), (5, 7, "5-7Y"), (7, 10, "7-10Y"),
           (10, 99, "10Y+")]
ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


# ---------------------------------------------------------------- girdi
def parse_nominal(v) -> float:
    """'1.000.000', '1,000,000.50', '1.000.000,50', '25mn', '2,5 milyon', '500bin', '1e6' -> TL."""
    if v is None:
        raise ValueError("nominal boş")
    if isinstance(v, (int, float, np.integer, np.floating)):
        if not np.isfinite(float(v)):
            raise ValueError("nominal sayı değil")
        return float(v)
    s = str(v).strip().lower().replace("₺", "").replace("tl", "").replace("try", "").replace(" ", "")
    s = s.replace(" ", "")
    mult = 1.0
    if re.fullmatch(r".*[0-9](m|mm)", s):
        raise ValueError(f"'{v}' belirsiz (M bin mi milyon mu?) — '10mn', '10 milyon' ya da 10.000.000 yazın")
    for suf, m in (("milyar", 1e9), ("milyon", 1e6), ("mlr", 1e9), ("mr", 1e9), ("bn", 1e9), ("mn", 1e6),
                   ("mio", 1e6), ("bin", 1e3), ("k", 1e3)):
        if s.endswith(suf) and len(s) > len(suf):
            s, mult = s[: -len(suf)], m
            break
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()+")
    if not s:
        raise ValueError("nominal boş")
    if "e" in s and re.fullmatch(r"[0-9.]+e[+-]?[0-9]+", s):
        x = float(s)
    else:
        if "." in s and "," in s:
            dec = "." if s.rfind(".") > s.rfind(",") else ","
            th = "," if dec == "." else "."
            s = s.replace(th, "").replace(dec, ".")
        elif "." in s or "," in s:
            sep = "." if "." in s else ","
            parts = s.split(sep)
            if len(parts) > 2 or (len(parts[-1]) == 3 and mult == 1.0):
                s = s.replace(sep, "")  # binlik ayırıcı
            else:
                s = s.replace(sep, ".")  # ondalık
        if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", s):
            raise ValueError(f"nominal okunamadı: {v!r}")
        x = float(s)
    return (-x if neg else x) * mult


def load(path: Path | None = None) -> list[dict]:
    path = Path(path or FILE)
    if not path.exists():
        return []
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rd = csv.reader(fh, delimiter=";")
        for r in rd:
            if not r or str(r[0]).strip().startswith("#") or str(r[0]).strip().lower() in ("isin", "kağıt", "kagit"):
                continue
            if len(r) < 2 or not str(r[0]).strip():
                continue
            try:
                rows.append({"isin": str(r[0]).strip().upper(), "nominal": parse_nominal(r[1])})
            except ValueError:
                continue
    return rows


def save(rows: list[dict], path: Path | None = None) -> list[dict]:
    """Doğrular ve yazar. Aynı ISIN birden çok kez girilmişse nominaller toplanır."""
    path = Path(path or FILE)
    agg, order, errs = {}, [], []
    for k, r in enumerate(rows, 1):
        isin = str(r.get("isin") or "").strip().upper()
        nom = r.get("nominal", r.get("nominal_TL"))
        if not isin and (nom in (None, "")):
            continue
        if not isin:
            errs.append(f"{k}. satır: ISIN boş")
            continue
        try:
            x = parse_nominal(nom)
        except ValueError as e:
            errs.append(f"{k}. satır ({isin}): {e}")
            continue
        if isin not in agg:
            order.append(isin)
            agg[isin] = 0.0
        agg[isin] += x
    if errs:
        raise ValueError("; ".join(errs[:5]) + (" ..." if len(errs) > 5 else ""))
    if path.exists():
        bak = path.with_name("portfoy.yedek.csv")
        bak.write_bytes(path.read_bytes())
    with path.open("w", encoding="utf-8", newline="") as fh:
        fh.write("# Portföy: ISIN (ya da BOND.xlsx kimliği) ; nominal TL. Panel > Portföy sayfasından düzenlenir.\n")
        w = csv.writer(fh, delimiter=";")
        w.writerow(COLS)
        for i in order:
            w.writerow([i, f"{agg[i]:.2f}"])
    return [{"isin": i, "nominal": agg[i]} for i in order]


# ---------------------------------------------------------------- analiz
def _bucket(t: float) -> str:
    for lo, hi, lab in BUCKETS:
        if lo <= t < hi:
            return lab
    return BUCKETS[-1][2]


def _hist_var(tahmin: dict | None, ttm: np.ndarray, dv01: np.ndarray, h: int) -> tuple[float, float, int]:
    """Tarihsel senaryo VaR %95 (TL, pozitif = zarar): geçmiş h günlük par getiri değişimleri her serinin
    vadesine doğrusal aktarılır, K/Z = −DV01 × Δy(bp)."""
    if not tahmin or not tahmin.get("gecmis") or not len(dv01):
        return np.nan, np.nan, 0
    T = np.array(tahmin["vade_yıl"], dtype=float)
    Y = np.array([[np.nan if v is None else v for v in tahmin["gecmis"][c]] for c in tahmin["vadeler"]], float).T
    Y = pd.DataFrame(Y).ffill().values
    out = []
    for hh in (1, h):
        if len(Y) <= hh + 10:
            out.append(np.nan)
            continue
        dY = (Y[hh:] - Y[:-hh]) * 100  # bp
        pnl = []
        for row in dY:
            ok = np.isfinite(row)
            if ok.sum() < 2:
                continue
            dy = np.interp(np.clip(ttm, T[ok].min(), T[ok].max()), T[ok], row[ok])
            pnl.append(float(-np.sum(dv01 * dy)))
        out.append(float(-np.percentile(pnl, 5)) if len(pnl) >= 20 else np.nan)
    return out[0], out[1], len(Y)


def analyze(rows: list[dict], tas_in: dict, tahmin: dict | None = None, cfg=None, spread_bp=None,
            horizon_days=None, base: str = "tlref", rate_pct=None, model: str | None = None, **_) -> dict:
    from . import tasima as TS

    min_bp = float(getattr(cfg, "portfoy_islem_min_bp", 10.0)) if cfg is not None else 10.0
    summ, df = TS.analyze(tas_in, spread_bp, horizon_days, base, rate_pct, tahmin=tahmin, model=model)
    H = int(summ["ufuk_gun"])
    by_isin = {s["isin"]: s for s in tas_in["seriler"]}
    id2isin = {str(s.get("kimlik") or "").upper(): s["isin"] for s in tas_in["seriler"] if s.get("kimlik")}
    U = df.set_index("isin")
    U = U[~U.index.duplicated()]
    per_nom = lambda col, i: float(U.at[i, col]) / 1e6 if np.isfinite(U.at[i, col]) else np.nan  # noqa: E731

    # ---- pozisyonlar
    pos, missing, warns = [], [], []
    agg = {}
    for r in rows:
        key = str(r["isin"]).strip().upper()
        isin = key if key in U.index else id2isin.get(key, key)
        agg.setdefault(isin, {"girilen": key, "nominal": 0.0})
        agg[isin]["nominal"] += parse_nominal(r["nominal"])
    for isin, a in agg.items():
        N = a["nominal"]
        if isin not in U.index:
            why = "geçerli ISIN biçimi değil" if not ISIN_RE.match(isin) else \
                "eğri evreninde yok (TÜFE/TLREF'li, kira sertifikası, vadesi geçmiş ya da BOND.xlsx'te olmayan seri)"
            missing.append({"isin": a["girilen"], "nominal_TL": N, "neden": why})
            continue
        u = U.loc[isin]
        s = by_isin[isin]
        kir = float(s["kirli"])
        mv = N * kir / 100.0
        dmod = float(u["dmod"]) if np.isfinite(u["dmod"]) else 0.0
        dv01 = mv * dmod / 1e4
        mk = s.get("makas_bp") or 0.0
        cost_1mn = kir * dmod * max(mk / 2.0, 1.0) / 1e4 * 1e4
        exp_1mn = float(u["beklenen_toplam_TL_1mn"])
        cr_1mn = float(u["toplam_TL_1mn"])
        sig = u.get("sinyal") or ""
        if not np.isfinite(exp_1mn):
            act, why = "TUT", "beklenti hesaplanamadı"
        elif exp_1mn > cost_1mn and N >= 0:
            act = "ARTIR"
            why = "beklenen K/Z işlem maliyetinin üstünde" + (" ve model sinyali AL" if sig == "AL" else "")
        elif exp_1mn < -cost_1mn and N > 0:
            act = "SAT" if sig == "SAT" else "AZALT"
            why = "beklenen K/Z eksi ve işlem maliyetinden büyük" + (" ve model sinyali SAT" if sig == "SAT" else "")
        else:
            act, why = "TUT", "beklenen K/Z işlem maliyeti bandının içinde"
        if N < 0:
            warns.append(f"{isin}: eksi nominal (açığa satış) olarak işlendi")
        pos.append({
            "isin": isin, "nominal_TL": N, "vadeye_yıl": float(u["vadeye_yıl"]), "kova": _bucket(float(u["vadeye_yıl"])),
            "getiri_%": u["getiri_%"], "kirli_fiyat": kir, "piyasa_değeri_TL": mv, "dmod": dmod, "DV01_TL": dv01,
            "taşıma_kayma_TL": cr_1mn * N / 1e6,
            "beklenen_eğri_TL": float(u["beklenen_eğri_TL_1mn"]) * N / 1e6,
            "spread_kapanışı_TL": float(u["spread_kapanışı_TL_1mn"]) * N / 1e6,
            "beklenen_TL": exp_1mn * N / 1e6, "beklenen_yıllık_bp": u["beklenen_yıllık_bp"],
            "risk_1σ_TL": float(u["risk_1σ_TL_1mn"]) * abs(N) / 1e6 if np.isfinite(u["risk_1σ_TL_1mn"]) else np.nan,
            "işlem_maliyeti_TL": cost_1mn * abs(N) / 1e6, "fonlamaya_göre": u["fonlamaya_göre"],
            "beklentiye_göre": u["beklentiye_göre"], "model_avantaj_bp": u["model_avantaj_bp"], "sinyal": sig,
            "makas_bp": s.get("makas_bp"), "fiyat": s.get("fiyat_kaynagi", ""), "öneri": act, "neden": why,
        })
    P = pd.DataFrame(pos)
    tot_mv = float(P["piyasa_değeri_TL"].sum()) if len(P) else 0.0
    if len(P):  # evrendeki yeri: beklenen yıllık getiri sırası (100 = evrenin en iyisi)
        ev = df["beklenen_yıllık_bp"].dropna().values
        P["evren_yüzdelik"] = [100.0 * float(np.mean(ev <= x)) if np.isfinite(x) and len(ev) else np.nan
                               for x in P["beklenen_yıllık_bp"].astype(float)]
    if len(P):
        P["ağırlık_%"] = 100 * P["piyasa_değeri_TL"] / tot_mv if tot_mv else np.nan
        P = P.sort_values("vadeye_yıl").reset_index(drop=True)

    # ---- öneriler (pozisyon bazında) ve evrenden al fikirleri
    recs = []
    for _, p in P.iterrows():
        if p["öneri"] == "TUT":
            continue
        recs.append({"tür": p["öneri"], "isin": p["isin"], "nominal_TL": p["nominal_TL"],
                     "beklenen_yıllık_bp": p["beklenen_yıllık_bp"], "beklenen_TL": p["beklenen_TL"],
                     "maliyet_TL": p["işlem_maliyeti_TL"], "açıklama": p["neden"]})
    held = set(P["isin"]) if len(P) else set()
    quoted = df["fiyat"].astype(str).str.startswith("piyasa")
    cand = df[(~df["isin"].isin(held)) & (df["beklentiye_göre"] == "UCUZ") & df["makas_bp"].notna() & quoted].copy()
    cand = cand.sort_values("beklenen_yıllık_bp", ascending=False).head(5)
    buys = [{"tür": "AL (portföyde yok)", "isin": r["isin"], "nominal_TL": None,
             "beklenen_yıllık_bp": r["beklenen_yıllık_bp"], "beklenen_TL": r["beklenen_toplam_TL_1mn"],
             "maliyet_TL": None, "açıklama": f"1 mn nominal için beklenen {r['beklenen_toplam_TL_1mn']:,.0f} TL "
                                            f"({H} gün); fonlamaya göre {r['fonlamaya_göre'] or '-'}"}
            for _, r in cand.iterrows()]

    # ---- DV01-nötr takaslar
    swaps = []
    for _, p in P.iterrows():
        if p["nominal_TL"] <= 0 or p["dmod"] <= 0:
            continue
        T0 = p["vadeye_yıl"]
        win = max(0.75, 0.3 * T0)
        best = None
        for _, c in df.iterrows():
            i = c["isin"]
            if i == p["isin"] or abs(c["vadeye_yıl"] - T0) > win or not np.isfinite(c["dmod"]) or c["dmod"] <= 0:
                continue
            if (c.get("makas_bp") is None or not np.isfinite(c["beklenen_toplam_TL_1mn"])
                    or not str(c.get("fiyat", "")).startswith("piyasa")):
                continue
            kb = float(by_isin[i]["kirli"])
            dv01_b_nom = kb / 100.0 * c["dmod"] / 1e4  # TL/bp per TL nominal
            Nb = p["DV01_TL"] / dv01_b_nom
            mkb = c.get("makas_bp") or 0.0
            cost_b = kb * c["dmod"] * max(mkb / 2.0, 1.0) / 1e4 * 1e4 * Nb / 1e6
            gain = (c["beklenen_toplam_TL_1mn"] * Nb / 1e6 - p["beklenen_TL"]) - cost_b - p["işlem_maliyeti_TL"]
            ann = gain / p["piyasa_değeri_TL"] * 365.0 / H * 1e4 if p["piyasa_değeri_TL"] else np.nan
            if np.isfinite(ann) and ann >= min_bp and (best is None or gain > best["net_kazanç_TL"]):
                best = {"tür": "TAKAS", "sat_isin": p["isin"], "sat_nominal_TL": p["nominal_TL"],
                        "al_isin": i, "al_nominal_TL": float(Nb), "vade_farkı_yıl": float(c["vadeye_yıl"] - T0),
                        "net_kazanç_TL": float(gain), "net_kazanç_yıllık_bp": float(ann),
                        "açıklama": (f"DV01 aynı ({p['DV01_TL']:,.0f} TL/bp); {p['isin']} beklenen "
                                     f"{p['beklenen_yıllık_bp']:.0f} bp → {i} {c['beklenen_yıllık_bp']:.0f} bp "
                                     f"(yıllık, fonlama sonrası); iki yarım makas düşüldü")}
        if best:
            swaps.append(best)
    swaps.sort(key=lambda x: -x["net_kazanç_TL"])

    # ---- portföy özeti
    k = {}
    if len(P):
        dv = float(P["DV01_TL"].sum())
        var1, varh, nh = _hist_var(tahmin, P["vadeye_yıl"].values, P["DV01_TL"].values,
                                   max(1, int(summ.get("ufuk_iş_günü", 20))))
        w = P["piyasa_değeri_TL"] / tot_mv if tot_mv else 0
        exp_tl = float(P["beklenen_TL"].sum())
        dy_w = -float(P["beklenen_eğri_TL"].sum()) / dv if dv else 0.0  # ≈ DV01 ağırlıklı beklenen Δy (bp)
        k = {"seri": int(len(P)), "nominal_TL": float(P["nominal_TL"].sum()), "piyasa_değeri_TL": tot_mv,
             "DV01_TL": dv, "süre": dv * 1e4 / tot_mv if tot_mv else np.nan,
             "ağırlıklı_getiri_%": float(np.nansum(w * P["getiri_%"])),
             "taşıma_kayma_TL": float(P["taşıma_kayma_TL"].sum()), "beklenen_eğri_TL": float(P["beklenen_eğri_TL"].sum()),
             "spread_kapanışı_TL": float(P["spread_kapanışı_TL"].sum()), "beklenen_TL": exp_tl,
             "beklenen_yıllık_bp": exp_tl / tot_mv * 365.0 / H * 1e4 if tot_mv else np.nan,
             "VaR95_1gün_TL": var1, "VaR95_ufuk_TL": varh, "VaR_gün_sayısı": nh,
             "beklenen_eğri_hareketi_bp_DV01_ağırlıklı": dy_w}
    sel = summ.get("tahmin_modeli", "RY")
    if sel == "RY":
        why = "rastgele yürüyüş seçildi"
        if tahmin and (model in (None, "", "otomatik")):
            b = str(summ.get("tahmin_ufku_dilimi", ""))
            why = (tahmin.get("secim", {}).get(b, {}).get("not") or why).split(" — ")[0]
        elif not tahmin:
            why = "tahmin yok"
        view = f"Eğri görüşü yok ({why}). Süre (DV01) kararı model dışı; öneriler taşıma, kayma ve spread kapanışından."
    else:
        dyw = k.get("beklenen_eğri_hareketi_bp_DV01_ağırlıklı", 0.0)
        view = (f"{summ.get('tahmin_modeli_adı')} (geri test becerisi %{(summ.get('seçilen_beceri_%') or 0):.0f}) "
                f"portföy vadelerinde {dyw:+.0f} bp getiri hareketi bekliyor → "
                + ("süreyi uzatmak lehine" if dyw < -2 else "süreyi kısaltmak lehine" if dyw > 2 else "süre nötr"))
    notes = []
    if len(P) and (P["öneri"].isin(["AZALT", "SAT"])).all() and summ.get("ucuz", 0) == 0:
        notes.append("Bu fonlamayla eğrinin tamamı negatif taşımada: pozisyon tutmanın gerekçesi ancak getirilerin "
                     "düşmesi beklentisi olabilir. Eldeki stok içinde hangisinin daha iyi olduğu için takas "
                     "fikirlerine ve 'evren yüzdeliği' sütununa bakın; fonlama girdisini (TLREF ± bp) kontrol edin.")
    kova = []
    if len(P):
        g = P.groupby("kova", sort=False).agg(DV01_TL=("DV01_TL", "sum"), piyasa_değeri_TL=("piyasa_değeri_TL", "sum"))
        order = [b[2] for b in BUCKETS]
        g = g.reindex([o for o in order if o in g.index])
        kova = [{"kova": i, "DV01_TL": float(r["DV01_TL"]), "piyasa_değeri_TL": float(r["piyasa_değeri_TL"])}
                for i, r in g.iterrows()]
    return {"ozet": {**k, "ufuk_gun": H, "fonlama": summ, "eğri_görüşü": view},
            "pozisyonlar": P.to_dict(orient="records") if len(P) else [],
            "oneriler": recs, "al_fikirleri": buys, "takaslar": swaps[:10], "kova": kova,
            "modelde_yok": missing, "uyarilar": warns + notes}


def clean(v):
    """JSON için: NaN/inf -> None, numpy -> python (iç içe)."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return None if not np.isfinite(f) else round(f, 6)
    if isinstance(v, pd.Timestamp):
        return v.date().isoformat()
    return v
