"""Uçtan uca çalıştırma: geçmiş -> bugünkü tablolar -> backtest -> Excel + grafik."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import analytics as A
from . import backtest as B
from .config import Config
from .pipeline import History, run_history
from .report import plot_cloud, plot_curve_history, plot_dashboard, write_excel
from .scenarios import implied_probabilities, path_distribution, scenario_pnl


def implied_steps(hist: History) -> pd.DataFrame:
    """PPK başına ima edilen değişim: Kalman varsa (belirsizliğiyle) ondan, yoksa fiyatlama eğrisinden."""
    cfg = hist.cfg
    kd = hist.kf.get(hist.asof)
    if kd is not None:
        ks = hist.kalman.step_change_stats(kd, cfg.ppk_effective())
        dec = {pd.Timestamp(e).date(): pd.Timestamp(d).date() for d, e in zip(cfg.ppk_dates, cfg.ppk_effective())}
        ks["PPK_karar"] = ks["etkin_tarih"].map(dec)
        ks["sd_bp"] = ks["sd_bp"] * np.sqrt(A.kf_scale(hist))
        ks["kaynak"] = "Kalman"
        return ks[["PPK_karar", "etkin_tarih", "ima_değişim_bp", "sd_bp", "kaynak"]]
    pp = A.ppk_path(hist)
    if pp.empty:
        return pp
    pp = pp.rename(columns={"ima_edilen_değişim_bp": "ima_değişim_bp"})
    pp["sd_bp"] = np.nan
    pp["kaynak"] = "fiyatlama eğrisi"
    return pp[["PPK_karar", "ima_değişim_bp", "sd_bp", "kaynak"]]


def scenario_sheets(hist: History, scenarios: pd.DataFrame | None) -> dict:
    cfg = hist.cfg
    asof = hist.asof
    snap = hist.snaps[asof]
    kd = hist.kf.get(asof)
    curve = kd.state.curve if kd is not None else hist.pc[asof].curve
    steps = implied_steps(hist)
    out = {"PPK_ima": steps.set_index("PPK_karar") if len(steps) else steps}
    if steps.empty:
        return out
    eff = {r.PPK_karar: pd.Timestamp(r.PPK_karar) + pd.Timedelta(days=cfg.ppk_effective_lag_days)
           for r in steps.itertuples()}
    if scenarios is not None and len(scenarios):
        sc = scenarios[scenarios["ppk_date"] > pd.Timestamp(asof) - pd.Timedelta(days=1)]
        probs = implied_probabilities(sc, steps)
        if len(probs):
            out["PPK_Olasılık"] = probs.set_index("PPK_karar")
            out["PPK_Yol_Dağılımı"] = path_distribution(probs).set_index("PPK_karar")
            first = probs["PPK_karar"].min()
            g = probs[probs["PPK_karar"] == first]
            m = float(g["piyasa_ima_ortalama_bp"].iloc[0])
            pnl = scenario_pnl(snap, curve, cfg, eff[first], m, list(g["sonuç_bp"]), list(g["desk_olasılık"]))
            pnl.insert(0, "ad", [b.name for b in snap.bonds])
            out[f"PPK_KZ_{first}"] = pnl
            return out
    # senaryo dosyası yoksa: bir sonraki toplantı için sürpriz ızgarası
    first = steps.iloc[0]
    m = float(first["ima_değişim_bp"])
    outcomes = [m + x for x in cfg.scn_surprises_bp]
    pnl = scenario_pnl(snap, curve, cfg, eff[first["PPK_karar"]], m, outcomes)
    pnl.columns = [f"sürpriz_{x:+d}bp" for x in cfg.scn_surprises_bp]
    pnl.insert(0, "ad", [b.name for b in snap.bonds])
    out[f"PPK_KZ_{first['PPK_karar']}"] = pnl
    return out


def run_all(static: pd.DataFrame, quotes: pd.DataFrame, anchor: pd.DataFrame | None, cfg: Config,
            out_dir, lookback_days: int = 250, do_backtest: bool = True, tag: str = "",
            extra_notes: list[str] | None = None, events: pd.DataFrame | None = None,
            scenarios: pd.DataFrame | None = None, panel_extra: dict | None = None,
            asof_settle=None, tarih: dict | None = None) -> tuple[History, dict]:
    """asof_settle: bugünkü fotoğrafın valörü (hafta sonu: son iş günü fiyatı + pazartesi valörü).
    tarih: takvim.date_process çıktısı (panelde 'tarih süreci')."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dates = [pd.Timestamp(d) for d in np.sort(quotes["date"].unique())]
    start = dates[max(0, len(dates) - lookback_days)]
    print(f"Eğriler tahmin ediliyor ({pd.Timestamp(start).date()} → {pd.Timestamp(dates[-1]).date()}) ...")
    hist = run_history(static, quotes, anchor, cfg, start=start, events=events, asof_settle=asof_settle)
    asof = hist.asof

    rc = A.rich_cheap(hist)
    ill = A.illiquid_pricing(hist)
    krd = A.key_rate_dv01(hist.snaps[asof], hist.pc[asof].curve, cfg)
    names = {b.isin: (b.name, b.maturity.date()) for b in hist.snaps[asof].bonds}
    krd.insert(0, "vade", [names[i][1] for i in krd.index])
    krd.insert(0, "ad", [names[i][0] for i in krd.index])
    krd.index.name = "isin"
    ct = A.curve_table(hist)
    ch = A.curve_history(hist)
    unc = A.uncertainty_curve_table(hist)
    _snap0 = hist.snaps[asof]
    _tmax = max((b.maturity - _snap0.settle).days / 365.0 for b in _snap0.bonds) + 0.25
    unc_fine = A.uncertainty_curve_table(hist, n=300, tenors=[round(float(x), 4) for x in np.linspace(0.05, _tmax, 90)])
    calib = A.kf_calibration(hist)
    scn = scenario_sheets(hist, scenarios)
    ev_sum = hist.events.summary(asof, hist.amt_out_mn) if hist.events is not None else pd.DataFrame()
    ev_list = hist.events.df.set_index("date") if hist.events is not None and not hist.events.empty else None

    snap, pc, fv, sv = hist.snaps[asof], hist.pc[asof], hist.fv[asof], hist.sv[asof]
    bench = [f"{b.isin} ({b.name})" for b, m in zip(snap.bonds, snap.benchmark) if m]
    qual = A.quality_table(hist)
    q_today = hist.quality.get(asof, {"ok": True, "neden": ""})
    n_bad = int((qual["durum"] == "KÖTÜ").sum()) if len(qual) else 0
    kd_today = hist.kf.get(asof)
    basis_pc = A.short_basis_bp(pc.curve, snap.anchor_cont)
    basis_kf = A.short_basis_bp(kd_today.state.curve, snap.anchor_cont) if kd_today is not None else np.nan
    pol = getattr(cfg, "policy_rate_pct", None)
    pol_cont = 365.0 * np.log1p(pol / 100.0 / 365.0) if pol is not None else None
    basis_pol = A.short_basis_bp(kd_today.state.curve if kd_today is not None else pc.curve, pol_cont)
    from . import tasima as TS
    from .takvim import fmt as tfmt

    from . import tahmin as TH

    print("Eğri tahmini ve geri testi (RY / vadeli / ortalamaya dönüş / TimesFM) ...")
    try:
        tah = TH.run_forecasts(hist, cfg, workdir=out_dir.parent / "data" if (out_dir.parent / "data").exists()
                               else out_dir, verbose=True)
        for h in tah["ufuklar"]:
            sec = tah["secim"][str(h)]
            print(f"  {h:>2} gün: {TH.MODEL_NAMES.get(sec['model'], sec['model'])}"
                  + (f" (RY'ye göre beceri %{sec['beceri_%']:.0f})" if sec["model"] != "RY" else
                     " — " + sec.get("not", "")))
    except Exception as e:  # tahmin raporu engellemesin
        print(f"(Eğri tahmini yapılamadı: {e})")
        tah = None
    try:
        tas_in = TS.build_inputs(hist, rc, cfg)
        tas_sum, tas_df = TS.analyze(tas_in, tahmin=tah)
    except Exception as e:  # taşıma hesabı raporu engellemesin
        print(f"(Fonlama/taşıma hesabı yapılamadı: {e})")
        tas_in, tas_sum, tas_df = None, None, None
    yq = [f"{snap.bonds[i].isin} ({snap.raw_last[i]:.2f} → {snap.clean_mid[i]:.2f})"
          for i in np.where(snap.yield_quoted)[0]] if snap.yield_quoted is not None else []
    ozet = pd.DataFrame({"değer": {
        "Tarih": str(pd.Timestamp(asof).date()),
        "Fiyat günü": tfmt(asof),
        "Valör": str(snap.settle.date()),
        "Valör (gün)": tfmt(snap.settle),
        "Çalıştırma": (tarih or {}).get("çalıştırma_metin", "-"),
        "Eğrideki tahvil (kotasyonlu)": int(snap.has_quote.sum()),
        "İyi kotasyonlu": int(snap.good.sum()),
        "Fiyatlama eğrisi RMSE (bp, ağırlıklı)": round(pc.rmse_bp, 2),
        "Adil değer eğrisi RMSE (bp)": round(fv.rmse_bp, 2),
        "Svensson RMSE (bp)": round(sv.rmse_bp, 2),
        "Çıpa gecelik (%)": (round(100 * 365 * np.expm1(snap.anchor_cont / 365), 3)
                             if snap.anchor_cont is not None else "yok — ilk segment tahmin edildi"),
        "Kısa uç bazı: ilk segment − TLREF (bp, fiyatlama eğrisi)": (round(basis_pc, 0) if np.isfinite(basis_pc)
                                                                      else "-"),
        "Kısa uç bazı (bp, Kalman)": round(basis_kf, 0) if np.isfinite(basis_kf) else "-",
        "Kısa uç bazı bugün": ("bonoyla ölçüldü" if hist.basis.get(asof, {}).get("ölçüldü")
                               else "son ölçüm taşındı (ilk segmentte vadesi dolan bono yok)"),
        "Kuponsuz (bono) primi (bp)": round(hist.pc[asof].zero_prem * 1e4, 0),
        "Değerlenmiş fiyatlı seri (alış=satış)": int(np.nansum(snap.evaluated)) if snap.evaluated is not None else 0,
        "Politika faizi (%)": pol if pol is not None else "-",
        "Kısa uç: ilk segment − politika faizi (bp)": round(basis_pol, 0) if np.isfinite(basis_pol) else "-",
        "Faiz olarak gelip fiyata çevrilen bono": "; ".join(yq) or "yok",
        "Bugünkü uyum": "İYİ" if q_today["ok"] else f"KÖTÜ — {q_today['neden']}",
        "Bugün ayıklanan veri hatası": q_today.get("ayıklanan", "") or "yok",
        "Geçmişte kötü uyumlu gün (istatistiğe girmedi)": f"{n_bad} / {len(qual)}",
        "Göstergeler": "; ".join(bench),
        "Sinyal kaynağı": cfg.signal_source,
        "Sinyal sayısı": int((rc["sinyal"] != "").sum()),
        "Olay filtresi nedeniyle engellenen sinyal": int(rc["olay"].str.contains("engellendi").sum()),
        "Kalman bulutu": "açık" if hist.kf else "kapalı",
        "Kalman varyans ölçeği (≈1 ise kalibre)": round(A.kf_scale(hist), 2) if hist.kf else "-",
        "Fonlama (rapordaki taşıma hesabı)": (f"{tas_sum['taban']} {tas_sum['spread_bp']:+.0f} bp = %"
                                               f"{tas_sum['fonlama_basit_pct']:.2f} basit, {tas_sum['ufuk_gun']} gün ufuk"
                                               if tas_sum else "-"),
        "Fonlamaya göre ucuz / pahalı seri": (f"{tas_sum['ucuz']} / {tas_sum['pahalı']}" if tas_sum else "-"),
        "Eğri tahmini (taşıma ufkunda kullanılan model)": (tas_sum.get("tahmin_modeli_adı", "-") if tas_sum else "-"),
        "Beklentiye göre ucuz / pahalı seri": (f"{tas_sum['beklentiye_göre_ucuz']} / {tas_sum['beklentiye_göre_pahalı']}"
                                                if tas_sum else "-"),
        "Fonlamaya göre pahalı ama beklentiye göre alınabilir": (tas_sum.get("pahalı_ama_alınabilir", "-")
                                                                  if tas_sum else "-"),
        "TimesFM": tah["timesfm"] if tah else "-",
        "Bireysel stopaj varsayımı (%)": cfg.retail_withholding_pct,
    }})
    ozet.index.name = "kalem"

    sheets = {"Özet": ozet, "RichCheap": rc, "LikitOlmayan": ill, "KRD_DV01": krd,
              "Eğri": ct.set_index("vade_yıl"), "Belirsizlik_Eğri": unc, **scn,
              "Geçmiş_Eğri": ch.set_index("tarih"), "Geçmiş_Kalite": qual}
    if tas_df is not None:
        sheets["Fonlama_Taşıma"] = tas_df.set_index("isin")
    if tah is not None:
        sheets["Tahmin"] = TH.live_table(tah)
        sheets["Tahmin_GeriTest"] = TH.summary_table(tah)
        sheets["Tahmin_GeriTest_Vade"] = pd.DataFrame(tah.get("geri_test_vade", []))
    from . import portfoy as PF

    pf_rows = PF.load()
    if pf_rows and tas_in is not None:
        try:
            pf = PF.analyze(pf_rows, tas_in, tahmin=tah, cfg=cfg, krd=krd, hist=hist)
            sheets["Portföy"] = pd.DataFrame(pf["pozisyonlar"])
            sheets["Portföy_Öneriler"] = pd.DataFrame(pf["oneriler"] + pf["al_fikirleri"] + pf["takaslar"])
            print(f"Portföy: {len(pf_rows)} satır; {len(pf['oneriler'])} öneri, {len(pf['takaslar'])} takas fikri")
        except Exception as e:
            print(f"(Portföy analizi yapılamadı: {e})")
    if ev_list is not None:
        sheets["Olaylar"] = ev_list
        sheets["Olay_Birikim"] = ev_sum
    out = {"rich_cheap": rc, "illiquid": ill, "krd": krd, "curve": ct, "curve_hist": ch, "uncertainty": unc,
           "calibration": calib, "scenarios": scn, "quality": qual, "basis_pc": basis_pc, "basis_kf": basis_kf,
           "basis_pol": basis_pol, "ozet": ozet, "tasima_girdi": tas_in, "tasima": tas_df, "tarih": tarih, "tahmin": tah,
           "uncertainty_fine": unc_fine}

    if do_backtest:
        print("Backtest: bir-dışarıda fiyatlama ...")
        loo = B.attach_kalman_loo(B.loo_pricing(hist), hist)
        loo_s = B.loo_summary(loo) if len(loo) else pd.DataFrame()
        print("Backtest: sinyaller ...")
        comp = B.compare_sources(hist)
        use_ev = hist.events is not None and not hist.events.empty
        trades, per_bond = B.signal_backtest(hist, A.SIGNAL_COLS[cfg.signal_source], use_events=use_ev)
        sens = B.sensitivity(hist, cfg.signal_source, use_events=use_ev)
        loo_s.index.name = "grup"
        sheets.update({"BT_Fiyatlama": loo_s, "BT_Kalibrasyon": calib, "BT_Sinyal_Kaynaklar": comp,
                       "BT_Sinyal_Seri": per_bond if len(per_bond) else pd.DataFrame(),
                       "BT_Duyarlılık": sens, "BT_İşlemler": trades, "BT_LOO_ham": loo})
        out.update({"loo": loo, "loo_summary": loo_s, "sources": comp, "trades": trades, "sens": sens})

    notes = [
        "NOTLAR",
        "Getiriler yıllık bileşik, ACT/365 (kendi içinde tutarlı; Bloomberg YLD_YTM ile birebir aynı olmayabilir).",
        "gösterge_spread: piyasa getirisi − fiyatlama eğrisi getirisi (bp). + = ucuz, − = pahalı.",
        "avantaj_bp: bugünkü sapma − son z_window günlük ortalaması. Sinyal için |z| ≥ z_giriş ve avantaj ≥ maliyet_katı × makas.",
        "carry/roll ve Fonlama_Taşıma: TLREF + funding_spread_bp ile gecelik fonlama, carry_horizon_days ufku; "
        "başabaş bp = ufuk sonunda getiri bu kadar yükselirse K/Z sıfır (+ = fonlamaya göre ucuz).",
        "Valör: fiyat günü + valör gecikmesi (Türkiye iş günü takvimi, tatiller.csv); hafta sonu çalıştırmada son iş "
        "günü fiyatları, valör sonraki ilk iş günü.",
        "Kupon takvimi: Hazine 6 ayda bir = 182 gün (364 günlük kupon yılı); işlemiş faiz dönem kuponu × gün / 182.",
        "KRD_DV01: 1 milyon TL nominal başına, sıfır faizde +1bp üçgen şok için TL kayıp.",
        "BT_Fiyatlama: seri eğriden çıkarılıp 'kotasyonu yokmuş gibi' fiyatlanır; model vs bayat fiyat kıyası.",
        "BT_Sinyal: getiri, fiyatlama (gösterge) eğrisine spread değişimiyle ölçülür — eğri hedge'li pozisyon varsayımı.",
        "Belirsizlik (Kalman bulutu): bulut_σ_bp = o vadede eğrinin 1σ belirsizliği; kf_bant_±bp_%90 = seri için %90 bant.",
        "z_bulutlu: avantaj / √(spread_sd² + bulut_σ²). Sinyal için avantaj ≥ unc_mult × bulut_σ da aranır.",
        "BT_Kalibrasyon: bir gün önceden tahmin bantlarının gerçekleşen kapsama oranı (nominal ile yakın olmalı).",
        "PPK sayfaları: ima edilen değişim ± sd; senaryo dosyası varsa piyasa-ima olasılıkları, yol dağılımı ve senaryo K/Z.",
        "Olaylar: TCMB alım günü seri eğriden çıkarılır, alım sonrası SAT sinyali engellenir, REJIM sonrası spread geçmişi sıfırlanır.",
        "Kısa uç bazı: eğrinin bugün→ilk PPK segmenti TLREF'e yumuşak bağlı; kısa bonolar TLREF'ten kalıcı farklı işlem görürse fark burada.",
        "Geçmiş_Kalite: kötü uyumlu günler (spread istatistiği, z-skor, backtest ve Kalman'a girmedi) ve ayıklanan kaba veri hataları.",
        f"Vergi sonrası getiri yaklaşık hesaptır (stopaj %{cfg.retail_withholding_pct:g}); vergi ekibiyle teyit edin.",
    ] + (extra_notes or [])
    d0 = pd.Timestamp(asof).date()
    write_excel(out_dir / f"dibs_egri_{d0}{tag}.xlsx", sheets, notes)
    images = [f"dibs_egri_{d0}{tag}.png", f"dibs_egri_gecmis_{d0}{tag}.png"]
    plot_dashboard(hist, rc, out_dir / images[0])
    plot_curve_history(hist, out_dir / images[1])
    if hist.kf:
        images.append(f"dibs_bulut_{d0}{tag}.png")
        plot_cloud(hist, out_dir / images[-1])
    try:  # panel (0_Panel.bat) için özet
        from . import panel_ozet as PO

        PO.write(out_dir / f"panel_ozet{tag}.json",
                 PO.build(hist, out, cfg, tag=tag, extra=panel_extra, images=images))
    except Exception as e:  # özet yazılamasa da rapor üretilmiş olsun
        print(f"(Panel özeti yazılamadı: {e})")
    print(f"Çıktılar: {out_dir.resolve()}")
    return hist, out
