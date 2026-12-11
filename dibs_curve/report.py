"""Excel raporu ve grafik."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .analytics import SIGNAL_COLS, residual_panel  # noqa: E402
from .pipeline import History  # noqa: E402


# ====================================================================== Excel
def write_excel(path, sheets: dict[str, pd.DataFrame], notes: list[str] | None = None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    path = Path(path)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, df in sheets.items():
            if df is None or len(df) == 0:
                df = pd.DataFrame({"bilgi": ["veri yok"]})
            df.to_excel(xw, sheet_name=name[:31], index=df.index.name is not None)
        wb = xw.book
        head_fill = PatternFill("solid", fgColor="1F3A5F")
        for ws in wb.worksheets:
            ws.freeze_panes = "B2"
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = head_fill
                c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[1].height = 42
            for j, col in enumerate(ws.iter_cols(min_row=1, max_row=min(ws.max_row, 200)), start=1):
                width = max(len(str(c.value)) if c.value is not None else 0 for c in col[1:]) if len(col) > 1 else 8
                width = min(max(width, 9), 28)
                ws.column_dimensions[get_column_letter(j)].width = width + 1
                for c in col[1:]:
                    if isinstance(c.value, float):
                        c.number_format = "0.00"
        if notes:
            ws = wb["Özet"] if "Özet" in wb.sheetnames else wb.worksheets[0]
            r0 = ws.max_row + 2
            for k, n in enumerate(notes):
                ws.cell(row=r0 + k, column=1, value=n)


# ====================================================================== grafik
def plot_dashboard(hist: History, rc: pd.DataFrame, path, title_suffix: str = ""):
    cfg = hist.cfg
    d = hist.asof
    snap, pc, fv, sv = hist.snaps[d], hist.pc[d], hist.fv[d], hist.sv[d]
    ttm = np.array([(b.maturity - snap.settle).days / 365.0 for b in snap.bonds])
    T = np.linspace(0.05, max(ttm.max(), 1.0), 300)

    fig = plt.figure(figsize=(13, 11))
    gs = fig.add_gridspec(3, 1, height_ratios=[1.35, 0.9, 1.0], hspace=0.38)

    # --- 1) getiriler
    ax = fig.add_subplot(gs[0])
    ax.plot(T, pc.curve.zero_annual(T) * 100, color="#1F3A5F", lw=2.0, label="Fiyatlama eğrisi (sıfır kupon)")
    ax.plot(T, fv.curve.zero_annual(T) * 100, color="#E07B39", lw=1.4, ls="--", label="Adil değer eğrisi (sıfır kupon)")
    ax.plot(T, sv.curve.zero_annual(T) * 100, color="#888888", lw=1.0, ls=":", label="Svensson (sıfır, karşılaştırma)")
    ax.scatter(ttm, pc.y_model * 100, marker="_", s=260, linewidths=2.2, color="#1F3A5F", zorder=4,
               label="Model getirisi (her seri, kupon etkisi dahil)")
    q = snap.has_quote
    good, bench = snap.good & q, snap.benchmark & q
    weak = q & ~snap.good
    yerr = np.vstack([(snap.y_mid - snap.y_ask) * 100, (snap.y_bid - snap.y_mid) * 100])
    yerr = np.nan_to_num(yerr)
    ax.errorbar(ttm[good & ~bench], snap.y_mid[good & ~bench] * 100, yerr=yerr[:, good & ~bench], fmt="o",
                ms=5, color="#2E7D32", ecolor="#2E7D32", alpha=0.85, capsize=2, label="Piyasa (iyi kotasyon, alış-satış)")
    ax.errorbar(ttm[weak], snap.y_mid[weak] * 100, yerr=yerr[:, weak], fmt="o", ms=5, mfc="white",
                color="#9E9E9E", ecolor="#BDBDBD", capsize=2, label="Piyasa (geniş makas / sadece son fiyat)")
    ax.scatter(ttm[bench], snap.y_mid[bench] * 100, marker="*", s=180, color="#C62828", zorder=5, label="Gösterge")
    noq = ~q
    ax.scatter(ttm[noq], pc.y_model[noq] * 100, marker="x", s=40, color="#1F3A5F", zorder=5,
               label="Kotasyonsuz seri (model fiyatı)")
    for isin, r in rc[rc["sinyal"] != ""].iterrows():
        i = snap.index_of(isin)
        ax.annotate(r["sinyal"].split()[0], (ttm[i], snap.y_mid[i] * 100), xytext=(6, 8), textcoords="offset points",
                    fontsize=9, fontweight="bold", color="#2E7D32" if r["sinyal"].startswith("AL") else "#C62828")
    ax.set_xlabel("Vadeye kalan (yıl)")
    ax.set_ylabel("Getiri (%, yıllık bileşik)")
    ax.set_title(f"Nominal DİBS eğrisi — {pd.Timestamp(d).date()}{title_suffix}   "
                 f"(nokta ile lacivert tire arası = seriye özgü spread)", fontsize=12, loc="left")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8.5, ncol=2, loc="upper right", frameon=False)

    # --- 2) forward + PPK
    ax = fig.add_subplot(gs[1])
    T2 = np.linspace(0, min(3.0, T.max()), 900)
    f = pc.curve.fwd(T2)
    ax.plot(T2, 100 * 365 * np.expm1(f / 365), color="#1F3A5F", lw=2, label="Gecelik forward (fiyatlama eğrisi, basit %)")
    for dd in cfg.ppk_effective():
        t = (dd - snap.settle).days / 365.0
        if 0 < t < T2.max():
            ax.axvline(t, color="#C62828", alpha=0.35, lw=1)
            ax.text(t, ax.get_ylim()[1] if False else np.nanmax(100 * 365 * np.expm1(f / 365)), " PPK",
                    fontsize=7.5, color="#C62828", va="top")
    if snap.anchor_cont is not None:
        ax.axhline(100 * 365 * np.expm1(snap.anchor_cont / 365), color="#666", ls=":", lw=1, label="Çıpa (TLREF)")
    ax.set_xlabel("Vade (yıl)")
    ax.set_ylabel("%")
    ax.set_title("Piyasanın ima ettiği politika faizi yolu (PPK basamakları)", fontsize=11, loc="left")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=8.5, frameon=False, loc="upper right")

    # --- 3) rich/cheap
    ax = fig.add_subplot(gs[2])
    src = {"pc": "gösterge_spread", "fv": "adil_sapma"}.get(cfg.signal_source, "gösterge_spread")
    col = f"{src}_avantaj_bp"
    r = rc[rc["iyi_kotasyon"] & rc[col].notna()].copy() if col in rc else rc.iloc[0:0]
    x = np.arange(len(r))
    colors = np.where(r["sinyal"].str.startswith("AL"), "#2E7D32",
                      np.where(r["sinyal"].str.startswith("SAT"), "#C62828", "#90A4AE"))
    ax.bar(x, r[col], color=colors)
    ax.errorbar(x, np.zeros(len(r)), yerr=cfg.cost_mult * r["makas_bp"].values, fmt="none", ecolor="#555",
                elinewidth=1, capsize=3, alpha=0.6)
    ax.axhline(0, color="#333", lw=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{v:.1f}y" for v in r["vadeye_yil"]], fontsize=8)
    ax.set_ylabel("bp  (+ ucuz / − pahalı)")
    ax.set_title("Rich/cheap: bugünkü sapma − kendi ortalaması (çubuk) ve makas (siyah aralık)",
                 fontsize=11, loc="left")
    ax.grid(alpha=0.25, axis="y")
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)


def plot_curve_history(hist: History, path):
    from .analytics import curve_history

    ch = curve_history(hist)
    fig, ax = plt.subplots(figsize=(12, 4.5))
    for c, color in zip([c for c in ch.columns if c.startswith("sıfır_")],
                        ["#90CAF9", "#42A5F5", "#1E88E5", "#1565C0", "#0D47A1"]):
        ax.plot(ch["tarih"], ch[c], label=c.replace("sıfır_", "").replace("_%", ""), color=color, lw=1.6)
    ax.plot(ch["tarih"], ch["çıpa_gecelik_%"], color="#C62828", lw=1, ls=":", label="Çıpa (gecelik, basit)")
    ax.set_title("Fiyatlama eğrisi sıfır faizleri (yıllık bileşik %)", loc="left")
    ax.grid(alpha=0.25)
    ax.legend(ncol=6, fontsize=8.5, frameon=False)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)


def plot_cloud(hist: History, path, n: int = 400):
    """Kalman bulutu: olası forward eğrileri, vadeye göre belirsizlik, iki vadede dağılım."""
    from .analytics import kf_scale

    d = hist.asof
    kd = hist.kf.get(d)
    if kd is None:
        return
    cfg = hist.cfg
    snap = hist.snaps[d]
    c = kf_scale(hist)
    curves = hist.kalman.sample_curves(kd, n=n, var_scale=c)
    ttm = np.array([(b.maturity - snap.settle).days / 365.0 for b in snap.bonds])
    tmax = float(ttm.max()) + 0.25  # en uzun serinin ötesi veri değil uzatma: çizilmez
    Tf = np.linspace(0.002, tmax, 700)
    F = np.array([100 * 365 * np.expm1(cv.fwd(Tf) / 365) for cv in curves])
    Tz = np.linspace(0.05, tmax, 200)
    Z = np.array([cv.zero_annual(Tz) for cv in curves]) * 1e4
    zsd = Z.std(0)

    fig = plt.figure(figsize=(12, 11.5))
    gs = fig.add_gridspec(3, 2, height_ratios=[1.25, 0.9, 0.85], hspace=0.42, wspace=0.22)
    ax = fig.add_subplot(gs[0, :])
    for k in range(len(F)):
        ax.plot(Tf, F[k], color="#1F3A5F", alpha=0.035, lw=0.8)
    ax.plot(Tf, 100 * 365 * np.expm1(kd.state.curve.fwd(Tf) / 365), color="#C62828", lw=1.6,
            label="Kalman tahmini (ortalama)")
    for dd in cfg.ppk_effective():
        t = (dd - snap.settle).days / 365
        if 0 < t < tmax:
            ax.axvline(t, color="#C62828", alpha=0.25, lw=0.8)
    lo, hi = np.percentile(F, 0.5), np.percentile(F, 99.5)
    ax.scatter(ttm[snap.benchmark], np.full(snap.benchmark.sum(), lo), marker="*", s=160, color="#C62828",
               zorder=5, label="Gösterge vadeleri")
    ax.set_xlim(0, tmax)
    ax.set_ylim(lo - 0.5, hi + 0.5)
    ax.set_title(f"Eğri bulutu — {pd.Timestamp(d).date()}: veriyle uyumlu {n} olası gecelik forward eğrisi",
                 loc="left", fontsize=12)
    ax.set_xlabel("Vade (yıl)")
    ax.set_ylabel("Gecelik forward (%, basit)")
    ax.legend(frameon=False, fontsize=9, loc="upper right")
    ax.grid(alpha=0.2)

    ax = fig.add_subplot(gs[1, :])
    ax.plot(Tz, zsd, color="#1F3A5F", lw=2, label="Eğri belirsizliği (sıfır faiz, 1σ)")
    sdf = kd.sd_fair_bp * np.sqrt(c)
    obs = kd.observed
    ax.scatter(ttm[obs & ~snap.benchmark], sdf[obs & ~snap.benchmark], color="#2E7D32", s=30, zorder=4,
               label="Seri adil değeri (bugün kotasyonlu)")
    ax.scatter(ttm[~obs], sdf[~obs], marker="x", color="#E07B39", s=40, zorder=4,
               label="Seri adil değeri (bugün kotasyon yok)")
    ax.scatter(ttm[snap.benchmark], sdf[snap.benchmark], marker="*", color="#C62828", s=170, zorder=5,
               label="Gösterge")
    ax.set_xlim(0, tmax)
    ax.set_ylim(0, None)
    ax.set_title("Belirsizlik vadeye ve seriye göre: göstergede dar, veri boşluğunda ve bayat seride geniş",
                 loc="left", fontsize=11)
    ax.set_xlabel("Vade (yıl)")
    ax.set_ylabel("bp (1σ)")
    ax.grid(alpha=0.2)
    ax.legend(frameon=False, fontsize=8.5, ncol=2, loc="upper left")

    cand = (Tz >= 0.5) & (Tz <= tmax)
    t_lo = float(Tz[cand][np.argmin(zsd[cand])])
    t_hi = float(Tz[cand][np.argmax(zsd[cand])])
    for j, (t, lab, col) in enumerate([(t_lo, "en dar", "#1F3A5F"), (t_hi, "en geniş", "#E07B39")]):
        ax = fig.add_subplot(gs[2, j])
        v = np.array([cv.zero_annual(np.array([t]))[0] for cv in curves]) * 1e4
        v = v - np.median(v)
        lim = max(40, np.percentile(np.abs(v), 99.5))
        ax.hist(v, bins=np.linspace(-lim, lim, 41), color=col, alpha=0.85)
        ax.set_title(f"{t:.1f} yıl ({lab}): sıfır faiz dağılımı, σ={v.std():.1f}bp", loc="left", fontsize=10)
        ax.set_xlabel("medyandan sapma (bp)")
        ax.set_yticks([])
        ax.grid(alpha=0.2)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)
