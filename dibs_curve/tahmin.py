"""Eğri tahmini: vade dilimi par getirilerinin H iş günü sonrası için tahmini ve geri testi.

Soru: "Bugün fonlamaya göre pahalı ama yarın daha da pahalı olacaksa yine alınır." Bunun için
getirinin ufuk boyunca ne kadar değişeceğine dair bir beklenti gerekir. Beklenti şu modellerden gelir:

* RY  — rastgele yürüyüş: getiri değişmez (piyasa bilgisinin hepsi bugünkü fiyatta).
* VADELİ — bugünkü eğrinin ima ettiği: H gün sonraki getiri = bugünkü forward eğrinin o vadedeki par
  getirisi. Bu, taşıma başabaşıyla aynı şeydir: bu model doğruysa fonlama üstü beklenen getiri sıfırdır.
* ORT — ortalamaya dönüş: her vade için son 120 günde AR(1); getiri kendi ortalamasına çekilir.
* TIMESFM — Google TimesFM 2.5 (200M, Apache-2.0) zaman serisi temel modeli. Ayrı bir Python
  ortamında çalışır (3.10+ gerekir); kurulu değilse atlanır (6_TimesFM_Kur.bat).

Her model geçmişte yürüyen pencereyle denenir (geri test): her başlangıç gününde yalnızca o güne kadar
olan veriyle tahmin, H gün sonrasıyla kıyas. Ölçü: ortalama mutlak hata (bp) ve rastgele yürüyüşe göre
beceri = 1 − MAE / MAE_RY, yön isabeti. Bir ufukta hiçbir model rastgele yürüyüşü anlamlı biçimde
geçemiyorsa "seçilen model" RY'dir: beklenen eğri hareketi 0 alınır (görüş yok). Faiz getirileri kısa
vadede çoğunlukla rastgele yürüyüşe yakındır; geri test bunu sizin verinizde ölçer.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .curves import DiscountCurve

ROOT = Path(__file__).resolve().parents[1]
TENORS = (0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 9.0)
HORIZONS = (1, 5, 20, 60)
MAX_H = 60
MODELS = ("RY", "VADELİ", "ORT", "TIMESFM")
MODEL_NAMES = {"RY": "Rastgele yürüyüş", "VADELİ": "Vadeli (eğrinin ima ettiği)", "ORT": "Ortalamaya dönüş",
               "TIMESFM": "TimesFM 2.5"}
TFM_DEFAULT_REPO = "google/timesfm-2.5-200m-pytorch"
TFM_LOCAL_DIR = ROOT / "modeller" / "timesfm-2.5-200m-pytorch"


class _Shifted(DiscountCurve):
    """s yıl sonra başlayan forward eğri: df(t) = DF(s+t) / DF(s)."""

    def __init__(self, base, s):
        self.base, self.s = base, float(s)

    def cum(self, t):
        t = np.asarray(t, dtype=float)
        return self.base.cum(self.s + t) - self.base.cum(self.s)

    def fwd(self, t):
        return self.base.fwd(self.s + np.asarray(t, dtype=float))


# ---------------------------------------------------------------- seriler
def tenor_series(hist, tenors=TENORS) -> tuple[pd.DataFrame, list]:
    """Her gün fiyatlama eğrisinin par getirileri (% yıllık bileşik). Kötü uyumlu günler ve verinin
    olmadığı uzun vadeler boş."""
    rows, curves = [], []
    for d in hist.dates:
        c = hist.pc[d].curve
        snap = hist.snaps[d]
        ok = hist.quality.get(d, {}).get("ok", True)
        max_t = max((b.maturity - snap.settle).days / 365.0 for b in snap.bonds)
        T = np.array(tenors)
        v = np.where(ok & (T <= max_t + 0.25), c.par_yield_annual(T) * 100, np.nan)
        rows.append(v)
        curves.append(c if ok else None)
    df = pd.DataFrame(rows, index=pd.DatetimeIndex(hist.dates), columns=[f"{t:g}Y" for t in tenors])
    keep = [c for c in df.columns if df[c].notna().mean() > 0.6]
    return df[keep], curves


def _bday_years(d0, h: int) -> float:
    from .takvim import get_calendar

    cal = get_calendar()
    return (cal.add(pd.Timestamp(d0), h) - cal.next_or_same(pd.Timestamp(d0))).days / 365.0


# ---------------------------------------------------------------- temel modeller
def fc_rw(y: np.ndarray, H: int) -> np.ndarray:
    return np.full(H, y[-1])


def fc_ort(y: np.ndarray, H: int, window: int = 120) -> np.ndarray:
    s = pd.Series(y).ffill().dropna().values[-window:]
    if len(s) < 30:
        return np.full(H, y[-1])
    x0, x1 = s[:-1], s[1:]
    A = np.vstack([np.ones_like(x0), x0]).T
    c, phi = np.linalg.lstsq(A, x1, rcond=None)[0]
    phi = float(np.clip(phi, 0.0, 0.995))
    mu = c / (1.0 - phi) if phi < 0.995 else s.mean()
    mu = float(np.clip(mu, s.min() - 5, s.max() + 5))
    last = s[-1]
    return mu + phi ** np.arange(1, H + 1) * (last - mu)


def fc_vadeli(curve, d0, tenor: float, H: int, dates_h: list | None = None, only=None) -> np.ndarray:
    """Bugünkü eğrinin ima ettiği H gün sonraki par getirisi (yol: h = 1..H). only verilirse yalnız o
    ufuklar hesaplanır, arası doğrusal doldurulur (geri testte hız için)."""
    out = np.full(H, np.nan)
    if curve is None:
        return out
    ks = range(H) if only is None else [h - 1 for h in only if h <= H]
    for k in ks:
        s = dates_h[k] if dates_h is not None else _bday_years(d0, k + 1)
        out[k] = float(_Shifted(curve, s).par_yield_annual(np.array([tenor]))[0] * 100)
    if only is not None:
        idx = np.array(list(ks))
        y0 = float(curve.par_yield_annual(np.array([tenor]))[0] * 100)
        out = np.interp(np.arange(H), np.concatenate([[-1], idx]), np.concatenate([[y0], out[idx]]))
    return out


# ---------------------------------------------------------------- TimesFM köprüsü
def timesfm_python(cfg) -> str | None:
    """TimesFM ortamının python.exe'si: ayarlardaki yol, yoksa kurulumun oluşturduğu timesfm_env."""
    p = getattr(cfg, "timesfm_python", None)
    cands = [p] if p else []
    for env in (ROOT / "timesfm_env",):
        cands += [env / "python.exe", env / "Scripts" / "python.exe", env / "bin" / "python"]
    for c in cands:
        if c and Path(c).exists():
            return str(c)
    return None


def timesfm_model_path(cfg) -> str:
    m = getattr(cfg, "timesfm_model", None)
    if m:
        return str(m)
    if (TFM_LOCAL_DIR / "model.safetensors").exists():
        return str(TFM_LOCAL_DIR)
    return TFM_DEFAULT_REPO


def run_timesfm(series: list[list], H: int, cfg, workdir: Path, verbose: bool = True) -> tuple[dict | None, str]:
    """Serileri ayrı Python ortamındaki tahmin_timesfm.py'ye verir. (sonuç, durum metni)."""
    py = timesfm_python(cfg)
    if not getattr(cfg, "use_timesfm", True):
        return None, "kapalı (Ayarlar)"
    if py is None:
        return None, "kurulu değil (6_TimesFM_Kur.bat)"
    workdir.mkdir(parents=True, exist_ok=True)
    fin, fout = workdir / "timesfm_girdi.json", workdir / "timesfm_cikti.json"
    if fout.exists():
        fout.unlink()
    fin.write_text(json.dumps({"seriler": series, "ufuk": int(H), "model": timesfm_model_path(cfg),
                               "max_context": int(getattr(cfg, "timesfm_max_context", 512))}), encoding="utf-8")
    script = ROOT / "tahmin_timesfm.py"
    t0 = time.time()
    try:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        for k in ("PYTHONPATH", "PYTHONHOME"):
            env.pop(k, None)
        r = subprocess.run([py, str(script), str(fin), str(fout)], capture_output=True, text=True,
                           timeout=int(getattr(cfg, "timesfm_timeout_s", 1200)), env=env, cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return None, "zaman aşımı"
    except OSError as e:
        return None, f"çalıştırılamadı: {e}"
    if r.returncode != 0 or not fout.exists():
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-3:]
        return None, "hata: " + " | ".join(tail)
    out = json.loads(fout.read_text(encoding="utf-8"))
    msg = f"çalıştı ({len(series)} seri, {time.time() - t0:.0f} sn)"
    if verbose:
        print(f"  TimesFM: {msg}")
    return out, msg


# ---------------------------------------------------------------- geri test + bugünkü tahmin
def run_forecasts(hist, cfg, workdir: Path | None = None, verbose: bool = True) -> dict:
    Y, curves = tenor_series(hist)
    dates = list(Y.index)
    N = len(dates)
    tenors = [float(c[:-1]) for c in Y.columns]
    start = min(int(getattr(cfg, "tahmin_bt_start", 60)), max(30, N // 3))
    step = int(getattr(cfg, "tahmin_bt_step", 2))
    origins = [i for i in range(start, N - 1, step)]
    live = N - 1
    Yf = Y.ffill()
    # VADELİ için başlangıç günlerinin iş günü -> yıl dönüşümü (önbellek)
    from .takvim import get_calendar

    cal = get_calendar()

    def hyears(i):
        d0 = cal.next_or_same(dates[i])
        return [(cal.add(d0, k + 1) - d0).days / 365.0 for k in range(MAX_H)]

    paths = {m: {} for m in MODELS}  # (i, j) -> yol
    for i in origins + [live]:
        hy = hyears(i)
        for j, T in enumerate(tenors):
            y = Yf.iloc[: i + 1, j].values
            if not np.isfinite(y[-1]):
                continue
            paths["RY"][(i, j)] = fc_rw(y, MAX_H)
            paths["ORT"][(i, j)] = fc_ort(y, MAX_H)
            paths["VADELİ"][(i, j)] = fc_vadeli(curves[i], dates[i], T, MAX_H, hy,
                                                only=None if i == live else HORIZONS)
    # TimesFM: tek çağrıda bütün başlangıçlar
    keys = sorted(paths["RY"].keys())
    series = [[None if not np.isfinite(v) else round(float(v), 6) for v in Yf.iloc[: i + 1, j].values] for i, j in keys]
    tfm, tfm_msg = run_timesfm(series, MAX_H, cfg, workdir or (ROOT / "data"), verbose)
    q_tfm = {}
    if tfm is not None:
        for k, key in enumerate(keys):
            paths["TIMESFM"][key] = np.asarray(tfm["nokta"][k], dtype=float)[:MAX_H]
            q_tfm[key] = np.asarray(tfm["kantiller"][k], dtype=float)[:MAX_H]  # (H, 9): %10..%90
    # geri test
    rows = []
    for m in MODELS:
        if not paths[m]:
            continue
        for h in HORIZONS:
            for j, T in enumerate(tenors):
                err, err_rw, hit = [], [], []
                for i in origins:
                    if i + h > N - 1 or (i, j) not in paths[m]:
                        continue
                    act = Y.iloc[i + h, j]
                    y0 = Yf.iloc[i, j]
                    if not (np.isfinite(act) and np.isfinite(y0)):
                        continue
                    f = paths[m][(i, j)][h - 1]
                    if not np.isfinite(f):
                        continue
                    err.append(abs(f - act) * 100)
                    err_rw.append(abs(y0 - act) * 100)
                    if m != "RY" and abs(f - y0) * 100 >= 0.5 and abs(act - y0) * 100 >= 0.5:
                        hit.append(np.sign(f - y0) == np.sign(act - y0))
                if len(err) >= 10:
                    mae, mae_rw = float(np.mean(err)), float(np.mean(err_rw))
                    rows.append({"model": m, "ufuk_gün": h, "vade": f"{T:g}Y", "MAE_bp": mae, "RY_MAE_bp": mae_rw,
                                 "beceri_%": 100 * (1 - mae / mae_rw) if mae_rw > 0 else np.nan,
                                 "yön_isabeti_%": 100 * float(np.mean(hit)) if hit else np.nan, "n": len(err)})
    bt = pd.DataFrame(rows)
    summ = (bt.groupby(["model", "ufuk_gün"]).agg(MAE_bp=("MAE_bp", "mean"), beceri_yüzde=("beceri_%", "mean"),
                                                   yön_isabeti_yüzde=("yön_isabeti_%", "mean"), n=("n", "min"))
            .reset_index() if len(bt) else pd.DataFrame())
    # seçim: her ufukta en iyi beceri; eşik altıysa RY
    min_skill = float(getattr(cfg, "tahmin_min_beceri_pct", 3.0))
    secim = {}
    for h in HORIZONS:
        cand = summ[(summ["ufuk_gün"] == h) & (summ["model"] != "RY")] if len(summ) else pd.DataFrame()
        best = cand.sort_values("beceri_yüzde", ascending=False).head(1) if len(cand) else cand
        if len(best) and best["beceri_yüzde"].iloc[0] >= min_skill and best["n"].iloc[0] >= 20:
            secim[h] = {"model": best["model"].iloc[0], "beceri_%": float(best["beceri_yüzde"].iloc[0])}
        else:
            short = not len(cand) or cand["n"].max() < 20
            secim[h] = {"model": "RY", "beceri_%": 0.0,
                        "not": ("geri test için geçmiş yetersiz — eğri görüşü yok" if short else
                                "hiçbir model rastgele yürüyüşü geçemedi — eğri görüşü yok")}
    # bugünkü tahmin yolları ve kantiller (TimesFM'in kendisi; diğerleri için geçmiş değişimlerden)
    hist_q = {}
    for j in range(len(tenors)):
        s = Y.iloc[:, j].dropna()
        hist_q[j] = {h: (np.nanpercentile(s.diff(h).dropna().values * 100, [10, 50, 90]) if len(s) > h + 20
                         else np.array([np.nan] * 3)) for h in range(1, MAX_H + 1)}
    canli = {}
    for m in MODELS:
        if not paths[m]:
            continue
        canli[m] = {}
        for j, T in enumerate(tenors):
            if (live, j) not in paths[m]:
                continue
            p = paths[m][(live, j)]
            if m == "TIMESFM" and (live, j) in q_tfm:
                q10, q90 = q_tfm[(live, j)][:, 0], q_tfm[(live, j)][:, -1]
            else:  # geçmiş h günlük değişimlerin dağılımı, medyanı çıkarılmış (geçmiş eğilim yola eklenmesin)
                q10 = np.array([p[h - 1] + (hist_q[j][h][0] - hist_q[j][h][1]) / 100 for h in range(1, MAX_H + 1)])
                q90 = np.array([p[h - 1] + (hist_q[j][h][2] - hist_q[j][h][1]) / 100 for h in range(1, MAX_H + 1)])
            canli[m][f"{T:g}Y"] = {"yol": [round(float(x), 4) for x in p],
                                   "q10": [round(float(x), 4) for x in q10], "q90": [round(float(x), 4) for x in q90]}
    son = {f"{T:g}Y": (None if not np.isfinite(Yf.iloc[-1, j]) else round(float(Yf.iloc[-1, j]), 4))
           for j, T in enumerate(tenors)}
    gecmis_n = min(N, 250)
    from .portfoy import clean

    return clean({
        "tarih": pd.Timestamp(dates[-1]).date().isoformat(), "vadeler": [f"{T:g}Y" for T in tenors],
        "vade_yıl": tenors, "son": son, "ufuklar": list(HORIZONS), "max_ufuk": MAX_H,
        "gecmis": {"tarih": [pd.Timestamp(d).date().isoformat() for d in dates[-gecmis_n:]],
                   **{c: [None if not np.isfinite(v) else round(float(v), 4) for v in Y[c].values[-gecmis_n:]]
                      for c in Y.columns}},
        "canli": canli, "secim": {str(h): v for h, v in secim.items()},
        "geri_test": summ.round(3).to_dict(orient="records") if len(summ) else [],
        "geri_test_vade": bt.round(3).to_dict(orient="records") if len(bt) else [],
        "timesfm": tfm_msg, "baslangic_sayisi": len(origins),
        "model_adlari": MODEL_NAMES,
    })


# ---------------------------------------------------------------- seri bazında beklenti
def pick_model(tah: dict, h_biz: int, model: str | None = None) -> tuple[str, int]:
    hs = [int(x) for x in tah.get("ufuklar", HORIZONS)]
    bucket = min(hs, key=lambda x: abs(np.log(max(h_biz, 1)) - np.log(x)))  # en yakın geri test ufku
    if model and model not in ("otomatik", "") and model in tah.get("canli", {}):
        return model, bucket
    sec = tah.get("secim", {}).get(str(bucket), {"model": "RY"})
    m = sec.get("model", "RY")
    return (m if m in tah.get("canli", {}) else "RY"), bucket


def expected_change(tah: dict | None, ttm: float, h_biz: int, model: str | None = None) -> tuple[float, float, str]:
    """(beklenen par getiri değişimi bp, 1σ bp, kullanılan model) — vadeye göre dilimler arası doğrusal."""
    if not tah or not tah.get("canli"):
        return 0.0, np.nan, "RY"
    m, _ = pick_model(tah, h_biz, model)
    h = int(np.clip(h_biz, 1, tah.get("max_ufuk", MAX_H)))
    T = np.array(tah["vade_yıl"], dtype=float)
    d, sd = [], []
    f = lambda x: np.nan if x is None else float(x)  # noqa: E731  (JSON'da NaN -> None)
    for c in tah["vadeler"]:
        p = tah["canli"].get(m, {}).get(c)
        y0 = f(tah["son"].get(c))
        if p is None or not np.isfinite(y0):
            d.append(np.nan), sd.append(np.nan)
            continue
        d.append((f(p["yol"][h - 1]) - y0) * 100)
        sd.append((f(p["q90"][h - 1]) - f(p["q10"][h - 1])) * 100 / 2.563)
    d, sd = np.array(d), np.array(sd)
    ok = np.isfinite(d)
    if not ok.any():
        return 0.0, np.nan, m
    x = float(np.clip(ttm, T[ok].min(), T[ok].max()))
    dd = float(np.interp(x, T[ok], d[ok])) if m != "RY" else 0.0
    ok2 = np.isfinite(sd)
    s = float(np.interp(x, T[ok2], sd[ok2])) if ok2.any() else np.nan
    return dd, s, m


def summary_table(tah: dict) -> pd.DataFrame:
    """Excel için: model × ufuk geri test özeti."""
    return pd.DataFrame(tah.get("geri_test", []))


def live_table(tah: dict) -> pd.DataFrame:
    """Excel için: bugünkü tahmin (her model, vade, 1/5/20/60 gün)."""
    rows = []
    for m, per in tah.get("canli", {}).items():
        for c, p in per.items():
            y0 = tah["son"].get(c)
            r = {"model": m, "vade": c, "bugün_%": y0}
            for h in tah["ufuklar"]:
                v = p["yol"][h - 1]
                r[f"{h}g_%"] = v
                r[f"{h}g_değişim_bp"] = None if (y0 is None or v is None) else (v - y0) * 100
            rows.append(r)
    return pd.DataFrame(rows)


if __name__ == "__main__":  # pragma: no cover
    print(__doc__)
    sys.exit(0)
