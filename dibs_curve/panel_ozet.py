"""Panel (0_Panel.bat) için çalışma özeti: output/panel_ozet.json.

Her çalıştırmanın sonunda run_all yazar. Panel bu dosyadan grafik ve tabloları çizer; Excel
raporu yine ayrıca yazılır.
"""
from __future__ import annotations

import datetime as dt
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__


def _js(v):
    """JSON'a uygun tek değer: NaN -> None, tarih -> 'YYYY-MM-DD', numpy -> python."""
    if v is None:
        return None
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, 6)
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        return None if pd.isna(v) else pd.Timestamp(v).strftime("%Y-%m-%d")
    if isinstance(v, dt.date):
        return v.isoformat()
    if v is pd.NaT:
        return None
    return v if isinstance(v, (int, str)) else str(v)


def table(df: pd.DataFrame | None, max_rows: int | None = None) -> dict | None:
    """DataFrame -> {"columns": [...], "rows": [[...]]} (indeks bir sütun olur)."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return None
    d = df.reset_index() if df.index.name is not None else df
    if max_rows is not None:
        d = d.head(max_rows)
    return {"columns": [str(c) for c in d.columns],
            "rows": [[_js(v) for v in row] for row in d.itertuples(index=False, name=None)]}


def _gun(d) -> str:
    from .takvim import fmt

    return fmt(d)


def _arr(x) -> list:
    return [_js(v) for v in np.asarray(x, dtype=float)]


def build(hist, out: dict, cfg, tag: str = "", extra: dict | None = None, images: list | None = None) -> dict:
    from . import analytics as A

    asof = hist.asof
    snap, pc, fv = hist.snaps[asof], hist.pc[asof], hist.fv[asof]
    kd = hist.kf.get(asof)
    ttm = np.array([(b.maturity - snap.settle).days / 365.0 for b in snap.bonds])
    tmax = float(ttm.max()) + 0.25
    T = np.round(np.linspace(0.05, tmax, 120), 4)
    anchor = 100 * 365 * np.expm1(snap.anchor_cont / 365) if snap.anchor_cont is not None else None
    Tf = np.round(np.linspace(0.0, min(3.0, tmax), 300), 4)

    egri = {"T": _arr(T), "fiyatlama_sifir": _arr(pc.curve.zero_annual(T) * 100),
            "fiyatlama_par": _arr(pc.curve.par_yield_annual(T) * 100),
            "adil_sifir": _arr(fv.curve.zero_annual(T) * 100),
            "fwd_T": _arr(Tf), "fiyatlama_fwd": _arr(100 * 365 * np.expm1(pc.curve.fwd(Tf) / 365)),
            "tlref": _js(anchor), "politika": _js(getattr(cfg, "policy_rate_pct", None))}
    if kd is not None:
        egri["kf_sifir"] = _arr(kd.state.curve.zero_annual(T) * 100)
        egri["kf_fwd"] = _arr(100 * 365 * np.expm1(kd.state.curve.fwd(Tf) / 365))
        unc = out.get("uncertainty_fine")
        if not isinstance(unc, pd.DataFrame) or not len(unc):
            unc = out.get("uncertainty")
        if isinstance(unc, pd.DataFrame) and len(unc):
            u = unc if "vade_yıl" in unc.columns else unc.reset_index()
            u = u[u["vade_yıl"] <= tmax]
            egri["bant"] = {"T": _arr(u["vade_yıl"]), "alt": _arr(u.get("sıfır_%5")), "ust": _arr(u.get("sıfır_%95")),
                            "sigma_bp": _arr(u.get("sıfır_σ_bp"))}

    # seri tablosu: RichCheap + kimlik (BOND.xlsx ID'si)
    rc = out.get("rich_cheap")
    if isinstance(rc, pd.DataFrame) and len(rc):
        rc = rc.copy()
        if "isin" not in rc.columns:
            rc = rc.reset_index()
        rc.insert(1, "kimlik", [cfg.ident(i) for i in rc["isin"]])

    kpi = []
    oz = out.get("ozet")
    if isinstance(oz, pd.DataFrame):
        for k, v in oz["değer"].items():
            kpi.append({"ad": str(k), "deger": _js(v)})

    ch = out.get("curve_hist")
    gecmis = None
    if isinstance(ch, pd.DataFrame) and len(ch):
        gecmis = {c: [_js(v) for v in ch[c]] for c in ch.columns}

    scn = out.get("scenarios") or {}
    fiyat = (extra or {}).get("fiyat_secimi")
    counts = None
    if isinstance(fiyat, pd.DataFrame) and len(fiyat):
        counts = {str(k): int(v) for k, v in fiyat["kaynak"].value_counts().items()}

    return {
        "meta": {"tarih": str(pd.Timestamp(asof).date()), "valor": str(snap.settle.date()),
                 "tarih_metin": _gun(asof), "valor_metin": _gun(snap.settle),
                 "olusturma": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "surum": __version__,
                 "sentetik": "SENTETIK" in tag.upper(), "etiket": tag},
        "kpi": kpi,
        "egri": egri,
        "seriler": table(rc),
        "likit": table(out.get("illiquid")),
        "ppk": {name: table(df) for name, df in scn.items() if isinstance(df, pd.DataFrame)},
        "gecmis": gecmis,
        "kalite": table(out.get("quality"), max_rows=300),
        "krd": table(out.get("krd")),
        "backtest": {"fiyatlama": table(out.get("loo_summary")), "sinyal_kaynaklar": table(out.get("sources"))},
        "fiyat": table(fiyat) if isinstance(fiyat, pd.DataFrame) else None,
        "fiyat_sayilari": counts,
        "baz_bp": {"fiyatlama": _js(out.get("basis_pc")), "kalman": _js(out.get("basis_kf")),
                   "politika": _js(out.get("basis_pol"))},
        "tarih": out.get("tarih"),
        "tasima_girdi": out.get("tasima_girdi"),
        "tahmin": out.get("tahmin"),
        "resimler": images or [],
    }


def write(path, data: dict) -> Path:
    path = Path(path)
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return path
