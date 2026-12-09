"""Bloomberg olmadan uçtan uca deneme: sentetik piyasa üretir, CSV'ye yazar, modeli çalıştırır
ve modelin bilinen "doğru" değerleri ne kadar geri bulduğunu raporlar.

    python demo_synthetic.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from dibs_curve.analytics import kf_scale
from dibs_curve.config import Config
from dibs_curve.data import load_anchor_csv, load_quotes_csv, load_static_csv
from dibs_curve.events import load_events_csv
from dibs_curve.runner import run_all
from dibs_curve.scenarios import load_scenarios_csv
from dibs_curve.synthetic import make_synthetic


def main():
    cfg = Config()
    static, quotes, anchor, events, truth = make_synthetic(asof="2026-12-09", n_days=230, seed=7, cfg=cfg)
    d = Path("data_synthetic")
    d.mkdir(exist_ok=True)
    static.to_csv(d / "static.csv", index=False)
    quotes.to_csv(d / "quotes.csv", index=False)
    anchor.to_csv(d / "anchor.csv", index=False)
    events.to_csv(d / "events.csv", index=False)
    # ÖRNEK desk senaryosu (uydurma olasılıklar — sadece mekanizmayı göstermek için)
    pd.DataFrame({"ppk_date": ["2026-12-10"] * 3 + ["2027-01-21"] * 3,
                  "change_bp": [0, -50, -100, 0, -50, -100],
                  "prob": [0.3, 0.5, 0.2, 0.2, 0.5, 0.3]}).to_csv(d / "ppk_scenarios.csv", index=False)

    # CSV yolunu da sınamak için dosyadan geri oku
    static, quotes, anchor = load_static_csv(d / "static.csv"), load_quotes_csv(d / "quotes.csv"), load_anchor_csv(d / "anchor.csv")
    events = load_events_csv(d / "events.csv")
    scen = load_scenarios_csv(d / "ppk_scenarios.csv")
    hist, out = run_all(static, quotes, anchor, cfg, "output_synthetic", lookback_days=230, tag="_SENTETIK",
                        extra_notes=["", "UYARI: Bu rapor SENTETİK veriyle üretilmiştir — gerçek piyasa değildir."],
                        events=events, scenarios=scen)

    # ------------------------------------------------------------ doğrulama
    lines = ["SENTETİK PİYASADA DOĞRULAMA", "=" * 60]
    tenors = np.array([0.25, 0.5, 1, 2, 3, 5, 7, 10])
    errs = []
    for day in hist.dates[-60:]:
        z_est = hist.pc[day].curve.zero_annual(tenors)
        z_true = truth["curves"][day].zero_annual(tenors)
        errs.append((z_est - z_true) * 1e4)
    errs = np.array(errs)
    lines.append("Fiyatlama eğrisi − gerçek eğri, sıfır faiz (bp), son 60 gün:")
    lines.append("  vade      : " + "  ".join(f"{t:>6g}Y" for t in tenors))
    lines.append("  ortalama  : " + "  ".join(f"{v:7.1f}" for v in errs.mean(0)))
    lines.append("  std       : " + "  ".join(f"{v:7.1f}" for v in errs.std(0)))
    bench_mu = np.mean([truth["mu"][i] for i, t in truth["tiers"].items() if t == 1])
    lines.append(f"  (Göstergelerin gerçek ortalama spread'i {bench_mu:.1f}bp; fiyatlama eğrisi göstergelere "
                 "oturduğu için bu kadarlık bir kayma beklenir.)")

    ill = out["illiquid"]
    tr = truth["truth"]
    tr_last = tr[tr["date"] == hist.asof].set_index("isin")["s_true_bp"]
    m = ill.join(tr_last, how="inner")
    m = m[m["spread_tahmini_bp"].notna() & m["not"].eq("")]
    rel_true = m["s_true_bp"] - bench_mu
    lines.append("")
    lines.append("Likit olmayan fiyatlama — bugünkü tahmini spread vs gerçek (göstergeye göre) spread:")
    lines.append(f"  seri sayısı={len(m)}, korelasyon={np.corrcoef(m['spread_tahmini_bp'], rel_true)[0, 1]:.2f}, "
                 f"ort. mutlak fark={np.mean(np.abs(m['spread_tahmini_bp'] - rel_true)):.1f}bp")
    if "loo_summary" in out and len(out["loo_summary"]):
        s = out["loo_summary"]
        lines.append("")
        lines.append("Bir-dışarıda fiyatlama (MAE, bp): Kalman / statik model / sadece eğri / bayat fiyat")
        for g, r in s.iterrows():
            lines.append(f"  {g:15s} n={int(r['gözlem']):4d}   {r.get('MAE_kalman', np.nan):6.1f} / "
                         f"{r['MAE_model']:6.1f} / {r['MAE_sadece_eğri']:6.1f} / {r['MAE_bayat_fiyat']:6.1f}")
    if "sources" in out:
        lines.append("")
        lines.append("Sinyal backtesti (net bp/işlem, gösterge eğrisine karşı hedge'li):")
        for k, r in out["sources"].iterrows():
            lines.append(f"  {k}: işlem={r['işlem']:.0f}  isabet={r['isabet']:.0%}  brüt={r['ort_brüt_bp']:.1f}  "
                         f"maliyet={r['ort_maliyet_bp']:.1f}  net={r['ort_net_bp']:.1f}")
    # Kalman bandının gerçek (gürültüsüz) getiriyi kapsama oranı — kotasyonsuz seriler dahil
    if hist.kf:
        c = np.sqrt(kf_scale(hist))
        rows = []
        for day in hist.dates[30:]:
            kd = hist.kf[day]
            snap = hist.snaps[day]
            ty = tr[tr["date"] == day].set_index("isin")["y_true"]
            for i, isin in enumerate(snap.isins):
                if isin in ty.index:
                    rows.append(((ty[isin] - kd.y_fair[i]) * 1e4 / (kd.sd_fair_bp[i] * c), bool(kd.observed[i])))
        z = pd.DataFrame(rows, columns=["z", "obs"])
        lines.append("")
        lines.append("Kalman bulutu kalibrasyonu — gerçek getirinin bant içinde kalma oranı (nominal %68 / %90):")
        for lab, g in [("tümü", z), ("bugün kotasyonlu", z[z.obs]), ("bugün kotasyonsuz", z[~z.obs])]:
            lines.append(f"  {lab:18s} n={len(g):5d}  %68 bant: {(g.z.abs() <= 1).mean():.0%}   "
                         f"%90 bant: {(g.z.abs() <= 1.645).mean():.0%}")
        cal = out.get("calibration")
        if cal is not None and len(cal):
            lines.append(f"  (inovasyon tabanlı varyans ölçeği: {cal['varyans_ölçeği'].iloc[0]:.2f})")
    txt = "\n".join(lines)
    print("\n" + txt)
    Path("output_synthetic/dogrulama_SENTETIK.txt").write_text(txt, encoding="utf-8")


if __name__ == "__main__":
    main()
