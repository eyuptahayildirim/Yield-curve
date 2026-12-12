"""Kurulum ve veri kontrolü.

    python kontrol.py              Bloomberg'e bağlanıp her seriyi kontrol eder (Terminal açık olmalı)
    python kontrol.py --csv data   Daha önce çekilmiş CSV verisini kontrol eder (Bloomberg gerekmez)

Kontrol edilenler
  1) Ortam: Python sürümü, paketler, Bloomberg API (blpapi), Anaconda paketleri değişmiş mi
  2) Bloomberg bağlantısı, universe.csv'deki her ISIN'in tanınması, kimlik formatı (sec_template)
  3) Bugünün fiyatları, kaynak şelalesiyle (ISL1 -> BGN -> BVAL): hangi seri hangi kaynaktan geldi.
     Fiyatı gelmeyen kaynak için teşhis: birkaç seride PX_LAST/PX_MID/PX_BID/PX_ASK'i farklı kimlik
     formatlarıyla ister, Bloomberg'in mesajını (yetki, alan yok...) Kaynak_Teşhisi sayfasına yazar. Ayrıca output/fiyat_kontrol_<tarih>.xlsx yazılır: aynı kuralı canlı
     BDP formülleriyle uygulayan Excel; Python'un seçtiğiyle satır satır karşılaştırır.
  4) Her seri için: tür (sabit/kuponsuz/TÜFE/TLREF), kupon ve vade, fiyat, fiyatın tarihi,
     alış > satış gibi bozuk fiyatlar; modelin hesabı ile Bloomberg'in hesabı (aynı valörde):
       - işlemiş faiz  (kupon takvimi ve valör doğru mu?)
       - getiri        (fiyat ve kupon verisi tutarlı mı?)
       - valör         (settings.py'deki settle_lag_days Bloomberg'le aynı mı?)
  5) Çıpa (TLREF) tickerı veri döndürüyor mu
  6) Son 30 günde her serinin kaç gün iki yönlü kotasyonu var, hangi kaynaktan
  7) Bugünkü verilerle eğri kurulup her serinin eğriden sapması — büyük sapma çoğu zaman
     veri hatasıdır (yanlış fiyat kaynağı, bayat fiyat, yanlış ISIN)

Sonuç ekrana yazılır ve output/kontrol_<tarih>.xlsx dosyasına kaydedilir.
Durumlar: OK = sorun yok, UYARI = bakılmalı, HATA = düzeltilmeden model doğru çalışmaz.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

CHECK_FIELDS = ["NAME", "CPN", "CPN_FREQ", "CPN_TYP", "MATURITY", "ISSUE_DT", "AMT_OUTSTANDING",
                "INFLATION_LINKED_INDICATOR", "FLOATER"]
PRICE_EXTRA = ("YLD_YTM_MID", "INT_ACC", "SETTLE_DT", "NXT_CPN_DT")  # seçilen kaynaktan (fiyatla tutarlı olsun diye)
MAX_LAST_SOURCE_SHARE = 0.5  # serilerin yarısından fazlası sonuncu kaynaktan (BVAL) geliyorsa uyar

# eşikler
PRICE_MIN, PRICE_MAX = 20.0, 150.0
ACCRUED_TOL = 0.02  # 100 nominal başına
YIELD_OUTLIER_BP = 25.0  # serinin getiri farkı, tüm serilerin medyan farkından bu kadar saparsa
YIELD_CONV_BP = 15.0  # medyan fark bundan büyükse konvansiyon farkı notu
STALE_DAYS = 5
CURVE_RESID_BP = 50.0


class Report:
    def __init__(self):
        self.rows = []

    def add(self, level: str, topic: str, msg: str):
        self.rows.append({"durum": level, "konu": topic, "açıklama": msg})
        mark = {"OK": "[ OK ]", "UYARI": "[ !! ]", "HATA": "[HATA]", "BİLGİ": "[ .. ]"}[level]
        try:
            print(f"{mark} {topic}: {msg}", flush=True)
        except UnicodeEncodeError:
            print(f"{mark} {topic}: {msg}".encode("ascii", "replace").decode("ascii"), flush=True)

    def count(self, level: str) -> int:
        return sum(r["durum"] == level for r in self.rows)


def section(title: str):
    print("\n" + "-" * 70 + f"\n{title}\n" + "-" * 70, flush=True)


# ====================================================================== 1) ortam
def check_environment(rep: Report, need_blpapi: bool) -> bool:
    section("1) Ortam")
    v = sys.version_info
    rep.add("OK" if v >= (3, 9) else "HATA", "Python", f"{sys.version.split()[0]} ({sys.executable})")
    ok = True
    for mod in ("numpy", "scipy", "pandas", "matplotlib", "openpyxl", "dateutil"):
        try:
            m = importlib.import_module(mod)
            rep.add("OK", f"paket {mod}", getattr(m, "__version__", "kurulu"))
        except Exception as e:
            rep.add("HATA", f"paket {mod}", f"yüklenemedi ({e}). 1_Paketleri_Kur.bat ile kurun.")
            ok = False
    # Anaconda: daha önce pip bu paketleri yükseltmiş mi? (aynı Anaconda'yı kullanan başka kodları bozabilir)
    try:
        from dibs_curve.ortam import conda_prefix, geri_alma_komutu, pip_ile_degisenler

        changed = pip_ile_degisenler()
        if changed:
            desc = ", ".join(f"{d} {c} -> {h}" for d, c, h in changed)
            rep.add("UYARI", "Anaconda paketleri",
                    f"Anaconda'nın kendi sürümü pip ile değiştirilmiş: {desc}. Bu model yine çalışır; ama aynı "
                    f"Anaconda'yı kullanan diğer programlarınız etkilenebilir. Sorun yaşarsanız eski sürümlere "
                    f"dönmek için: {geri_alma_komutu(changed)}")
        elif conda_prefix() is not None:
            rep.add("OK", "Anaconda paketleri", "Anaconda'nın kendi sürümleri yerinde (pip ile değiştirilmemiş)")
    except Exception:
        pass
    if need_blpapi:
        try:
            m = importlib.import_module("blpapi")
            rep.add("OK", "blpapi", getattr(m, "__version__", "kurulu"))
        except Exception as e:
            rep.add("HATA", "blpapi", f"yüklenemedi ({e}). 1_Paketleri_Kur.bat ile kurun.")
            ok = False
    return ok


# ====================================================================== yardımcılar
def _num(x):
    import numpy as np

    try:
        return float(x)
    except (TypeError, ValueError):
        return np.nan


def _date(x):
    import pandas as pd

    try:
        return None if x is None or (isinstance(x, float) and x != x) else pd.Timestamp(x).normalize()
    except Exception:
        return None


def series_checks(rep: Report, rows: list[dict], cfg, today, with_bbg: bool, valor=None):
    """rows: her ISIN için sözlük (static + fiyat + varsa Bloomberg hesapları). today: fiyat günü;
    valor: modelin valörü (hafta sonu: sonraki ilk iş günü)."""
    import numpy as np
    import pandas as pd

    from dibs_curve.bonds import Bond, yield_from_price
    from dibs_curve.data import settle_date

    our_settle = pd.Timestamp(valor) if valor is not None else settle_date(today, cfg.settle_lag_days)
    out = []
    bbg_settles = []
    for r in rows:
        notes, level = [], "OK"

        def flag(lv, msg):
            nonlocal level
            notes.append(msg)
            if lv == "HATA" or (lv == "UYARI" and level == "OK"):
                level = lv

        rec = {"isin": r["isin"], "ad": r.get("name"), "tür": r.get("kind")}
        if r.get("source"):
            rec["kaynak"] = r.get("source")
        if r.get("error"):
            flag("HATA", f"Bloomberg tanımadı: {r['error']}")
            rec.update({"durum": level, "notlar": "; ".join(notes)})
            out.append(rec)
            continue
        mat = _date(r.get("maturity"))
        cpn, freq = _num(r.get("coupon")), _num(r.get("freq"))
        rec.update({"vade": None if mat is None else mat.date(), "kupon_%": cpn, "frekans": freq})
        kind = r.get("kind")
        if kind not in ("FIXED", "ZERO"):
            notes.append(f"{kind}: nominal eğriye girmez (beklenen)")
        if mat is None:
            flag("HATA", "vade tarihi yok")
        elif mat <= today:
            flag("UYARI", "vadesi geçmiş — universe.csv'den çıkarın")
        if kind == "FIXED" and (not np.isfinite(freq) or freq not in (1, 2, 4)):
            flag("UYARI", f"kupon frekansı beklenmedik ({freq})")
        if kind == "ZERO" and np.isfinite(cpn) and cpn > 0:
            flag("UYARI", "kuponsuz görünüyor ama kupon > 0")

        bid, ask, last = _num(r.get("bid")), _num(r.get("ask")), _num(r.get("last"))
        if kind == "ZERO" and mat is not None and mat > our_settle and np.isfinite(last):
            from dibs_curve.data import looks_like_yield, simple_yield_to_price

            days = (mat - our_settle).days
            if bool(looks_like_yield(np.array([last]), np.array([days]), cfg)[0]):
                notes.append(f"kaynak fiyat yerine basit faiz veriyor (%{last:.2f}) — model fiyata çevirir")
                rec["ham_son"] = last
                cv = [float(simple_yield_to_price(x, days)) if np.isfinite(x) else x for x in (bid, ask, last)]
                bid, ask = (min(cv[0], cv[1]), max(cv[0], cv[1])) if np.isfinite(cv[0]) and np.isfinite(cv[1]) else (cv[0], cv[1])
                last = cv[2]
        rec.update({"alış": bid, "satış": ask, "son": last})
        two = np.isfinite(bid) and np.isfinite(ask)
        if two and bid > ask:
            flag("HATA", "alış > satış (bozuk kotasyon)")
        if not two and not np.isfinite(last) and r.get("stale_date") is not None:
            sd = _date(r.get("stale_date"))
            rec.update({"son_bilinen_fiyat": _num(r.get("stale_px")), "son_bilinen_tarih": sd.date() if sd else None,
                        "son_bilinen_kaynak": r.get("stale_src")})
            flag("UYARI", f"bugün güncel fiyat yok (bayat; son fiyat {sd.date() if sd else '?'}, {r.get('stale_src')}) — "
                          "bugünkü eğriye girmez, adil fiyatı raporun LikitOlmayan sayfasında")
        elif not two and not np.isfinite(last):
            flag("UYARI", "fiyat yok (hiçbir kaynakta PX_LAST yok — ALLQ ekranından kontrol edin)")
        elif not two:
            flag("UYARI", "sadece son fiyat var (alış/satış yok)")
        for nm, px in (("alış", bid), ("satış", ask), ("son", last)):
            if np.isfinite(px) and not (PRICE_MIN <= px <= PRICE_MAX):
                flag("UYARI", f"{nm} fiyatı olağandışı ({px:.3f}) — fiyat mı getiri mi geliyor?")
        upd = _date(r.get("last_update"))
        if upd is not None:
            rec["son_güncelleme"] = upd.date()
            age = int(np.busday_count(upd.date(), today.date()))
            if age > STALE_DAYS:
                flag("UYARI", f"kotasyon {age} iş günü eski (bayat)")

        mid = (bid + ask) / 2 if two else last
        if kind in ("FIXED", "ZERO") and mat is not None and mat > today and np.isfinite(mid):
            b = Bond(r["isin"], str(r.get("name")), mat, cpn if np.isfinite(cpn) else 0.0,
                     int(freq) if np.isfinite(freq) else 0, kind, issue_date=_date(r.get("issue_date")))
            bs = _date(r.get("bbg_settle")) if with_bbg else None
            settle = bs or our_settle
            if bs is not None:
                bbg_settles.append(bs)
            t, a, acc = b.cashflows(settle)
            if len(t):
                y = yield_from_price(t, a, mid + acc)
                rec.update({"valör": settle.date(), "bizim_işlemiş_faiz": acc, "bizim_getiri_%": y * 100})
                if with_bbg:
                    bacc, by = _num(r.get("bbg_accrued")), _num(r.get("bbg_yield"))
                    rec.update({"BBG_işlemiş_faiz": bacc, "BBG_getiri_%": by})
                    if np.isfinite(bacc) and abs(bacc - acc) > ACCRUED_TOL:
                        flag("UYARI", f"işlemiş faiz farklı (model {acc:.4f}, BBG {bacc:.4f}) — kupon takvimi?")
                    pc_, nc_ = b.prev_next_coupon(settle)
                    bnc = _date(r.get("bbg_next_cpn"))
                    if kind == "FIXED" and bnc is not None:
                        rec.update({"sonraki_kupon_model": nc_.date(), "sonraki_kupon_BBG": bnc.date()})
                        if bnc != nc_:
                            flag("UYARI", f"sonraki kupon tarihi farklı (model {nc_.date()}, BBG {bnc.date()})")
                    if np.isfinite(by):
                        rec["getiri_farkı_bp"] = (y * 100 - by) * 100
        rec.update({"durum": level, "notlar": "; ".join(notes)})
        out.append(rec)

    df = pd.DataFrame(out)
    # getiri farkı: konvansiyon (tüm serilerde aynı) vs seriye özgü sapma
    if with_bbg and "getiri_farkı_bp" in df and df["getiri_farkı_bp"].notna().sum() >= 3:
        fixed = df[(df["tür"] == "FIXED") & df["getiri_farkı_bp"].notna()]
        base = fixed if len(fixed) >= 3 else df[df["getiri_farkı_bp"].notna()]
        med = float(base["getiri_farkı_bp"].median())
        if abs(med) > YIELD_CONV_BP:
            rep.add("BİLGİ", "getiri konvansiyonu",
                    f"model ile Bloomberg getirisi arasında ortak {med:+.0f}bp fark var. Bu genelde bileşik/basit "
                    "getiri farkıdır; model kendi içinde tutarlı olduğu için sorun değil.")
        else:
            rep.add("OK", "getiri konvansiyonu", f"model ile Bloomberg getirisi uyumlu (medyan fark {med:+.1f}bp)")
        dev = (df["getiri_farkı_bp"] - med).abs()
        for i in df.index[dev > YIELD_OUTLIER_BP]:
            note = f"getiri diğer serilerden {dev[i]:.0f}bp farklı sapıyor — fiyat/kupon verisini kontrol edin"
            df.loc[i, "notlar"] = (df.loc[i, "notlar"] + "; " if df.loc[i, "notlar"] else "") + note
            if df.loc[i, "durum"] == "OK":
                df.loc[i, "durum"] = "UYARI"
    # valör
    if with_bbg and bbg_settles:
        from dibs_curve.takvim import fmt

        common = pd.Series(bbg_settles).mode().iloc[0]
        if common != our_settle:
            rep.add("UYARI", "valör",
                    f"Bloomberg valörü {fmt(common)}, model valörü {fmt(our_settle)} (Türkiye takvimi, tatiller.csv). "
                    f"Bloomberg'in kuralı doğruysa panel > Ayarlar > Valör gecikmesi; tatil eksikse panel > Takvim. "
                    f"Fark kısa vadeli bonoların getirisini kaydırır.")
        else:
            rep.add("OK", "valör", f"model ve Bloomberg aynı valörü kullanıyor ({fmt(common)})")
    if with_bbg and "sonraki_kupon_BBG" in df:
        m = df["sonraki_kupon_BBG"].notna()
        n_diff = int((m & (df["sonraki_kupon_BBG"] != df["sonraki_kupon_model"])).sum())
        if m.sum():
            rep.add("UYARI" if n_diff else "OK", "kupon takvimi",
                    f"{n_diff}/{int(m.sum())} kuponlu seride sonraki kupon tarihi Bloomberg'den farklı — Seri_Kontrol"
                    if n_diff else f"{int(m.sum())} kuponlu serinin hepsinde kupon tarihleri Bloomberg'le aynı (182 gün)")
    for lv, word in (("HATA", "hata"), ("UYARI", "uyarı")):
        n = int((df["durum"] == lv).sum()) if len(df) else 0
        if n:
            rep.add(lv, "seriler", f"{n} seride {word} var — Seri_Kontrol sayfasına bakın")
    if len(df) and (df["durum"] == "OK").all():
        rep.add("OK", "seriler", f"{len(df)} serinin hepsi kontrolden geçti")
    return df


def coverage_table(quotes, today, isins=None):
    import pandas as pd

    q = quotes[quotes["date"] >= today - pd.Timedelta(days=30)]
    two = q["bid"].notna() & q["ask"].notna()
    cov = q.assign(two=two).groupby("isin").agg(iki_yönlü_gün=("two", "sum"), herhangi_fiyat_gün=("date", "nunique"),
                                                 son_tarih=("date", "max"))
    cov["son_tarih"] = cov["son_tarih"].dt.date
    if isins is not None:  # hiç fiyatı gelmeyen seriler de listede görünsün
        cov = cov.reindex(list(isins))
        cov[["iki_yönlü_gün", "herhangi_fiyat_gün"]] = cov[["iki_yönlü_gün", "herhangi_fiyat_gün"]].fillna(0).astype(int)
    cov.index.name = "isin"
    return cov.sort_values("iki_yönlü_gün")


def curve_fit_check(rep: Report, static, quotes_day, anchor_pct, cfg, today, settle=None):
    import numpy as np
    import pandas as pd

    from dibs_curve.curves import PricingCurveFitter
    from dibs_curve.data import build_snapshot, make_bonds
    from dibs_curve.pipeline import _bench_from_vol

    section("7) Bugünkü verilerle eğri")
    bonds = make_bonds(static, cfg)
    vol = quotes_day.set_index("isin")["volume"] if "volume" in quotes_day else pd.Series(dtype=float)
    bench = _bench_from_vol(vol, bonds, today, cfg)
    snap = build_snapshot(bonds, quotes_day, today, cfg, bench, anchor_pct, settle=settle)
    n = int(snap.has_quote.sum())
    if n < 6:
        rep.add("UYARI", "eğri", f"eğri için yeterli kotasyon yok ({n} seri; en az 6 gerekli)")
        return pd.DataFrame()
    fit = PricingCurveFitter(cfg).fit(snap)
    lvl = "OK" if fit.rmse_bp < 15 else "UYARI"
    rep.add(lvl, "eğri uyumu", f"{n} seriyle kuruldu, ağırlıklı hata (RMSE) {fit.rmse_bp:.1f}bp "
                               f"{'(iyi)' if lvl == 'OK' else '(yüksek — aşağıdaki serilere bakın)'}")
    rows = []
    for i, b in enumerate(snap.bonds):
        e = fit.err_bp[i]
        rows.append({"isin": b.isin, "ad": b.name, "vadeye_yıl": round((b.maturity - snap.settle).days / 365, 2),
                     "gösterge": bool(snap.benchmark[i]), "piyasa_getiri_%": snap.y_mid[i] * 100,
                     "eğri_getiri_%": fit.y_model[i] * 100, "sapma_bp": e, "makas_bp": snap.ba_bp[i],
                     "eğriye_girdi": bool(fit.used[i])})
    df = pd.DataFrame(rows).sort_values("vadeye_yıl")
    bad = df[df["sapma_bp"].abs() > CURVE_RESID_BP]
    for r in bad.itertuples():
        rep.add("UYARI", f"eğri sapması {r.isin}", f"{r.sapma_bp:+.0f}bp — bayat/yanlış fiyat ya da yanlış "
                                                    "ISIN olabilir")
    if bad.empty:
        rep.add("OK", "eğri sapmaları", f"hiçbir seri eğriden {CURVE_RESID_BP:.0f}bp'den fazla sapmıyor")
    if snap.anchor_cont is None:
        rep.add("UYARI", "çıpa", "TLREF verisi olmadan kuruldu; ilk segment tahmin edildi")
    return df


# ====================================================================== Bloomberg modu
def run_bloomberg(rep: Report, today, valor=None):
    import pandas as pd

    from dibs_curve.bbg import BloombergClient, _classify, fetch_prices_waterfall, fetch_quotes_history
    from dibs_curve.bbg import (STALE, diagnose_source, diagnosis_text, fetch_static, identifier_help,
                                resolve_template, waterfall_summary)
    from dibs_curve.bbg import resolve_ids
    from dibs_curve.universe import load_universe, universe_source
    from dibs_curve.ayarlar import apply_overrides
    from settings import CFG

    apply_overrides(CFG)

    section("2) Bloomberg bağlantısı ve evren")
    src = universe_source()
    try:
        ids = load_universe()
    except Exception as e:
        rep.add("HATA", src, str(e))
        return {}
    if not ids:
        rep.add("HATA", src, "boş — A sütununa (A1 başlık) Bloomberg kimliklerini yazın")
        return {}
    rep.add("OK", src, f"{len(ids)} kâğıt (ör. {', '.join(ids[:3])})")
    isins = ids
    try:
        client = BloombergClient(CFG.bbg_host, CFG.bbg_port)
    except Exception as e:
        rep.add("HATA", "Bloomberg", f"bağlanılamadı: {e}. Terminal açık ve oturum açık mı? "
                                     f"({CFG.bbg_host}:{CFG.bbg_port})")
        return {}
    sources = CFG.sources()
    rep.add("OK", "Bloomberg", f"bağlandı ({CFG.bbg_host}:{CFG.bbg_port}); fiyat kaynağı sırası: "
                               f"{' -> '.join(sources)}")
    out = {}
    try:
        res = resolve_template(client, ids, CFG, verbose=False)
        if res["template"] is None:
            rep.add("HATA", "kimlik formatı", identifier_help(res, CFG))
            return out
        isins = resolve_ids(client, ids, CFG)
        if CFG.id_map:
            n_un = sum(1 for k in isins if k not in CFG.id_map)
            rep.add("OK" if not n_un else "UYARI", "ISIN eşleşmesi",
                    f"{len(CFG.id_map)} kimliğin ISIN'i bulundu" + (f"; {n_un} kimliğin ISIN'i bulunamadı" if n_un else ""))
        if res["changed"]:
            rep.add("UYARI", "kimlik formatı",
                    f"settings.py'deki sec_template ({res['configured']!r}) Bloomberg'de tanınmadı; {res['template']!r} "
                    f"çalışıyor ve bu kontrolde o kullanıldı (örnek: {CFG.sec_id(ids[0], sources[0])}). "
                    f'settings.py\'de sec_template="{res["template"]}" yazın.')
        else:
            rep.add("OK", "kimlik formatı", f"{CFG.sec_template!r} çalışıyor (örnek: {CFG.sec_id(ids[0], sources[0])})")
        secs = [CFG.sec_id(i) for i in isins]
        raw = client.ref(secs, CHECK_FIELDS)
        raw["isin"] = raw["security"].map(dict(zip(secs, isins)))
        errs = {}
        if "error" in raw:
            errs = {r["isin"]: r["error"] for _, r in raw.iterrows() if isinstance(r.get("error"), str)}
        bad = list(errs)
        if bad:
            rep.add("HATA", "kimlik", f"{len(bad)} kâğıt {CFG.static_source} kaynağıyla tanınmadı: "
                                      f"{', '.join(CFG.ident(b) for b in bad[:10])}"
                                    f"{' ...' if len(bad) > 10 else ''}.")
        else:
            rep.add("OK", "kimlik", f"hepsi tanındı ({CFG.static_source})")

        section("3) Fiyat gününün fiyatları: kaynak şelalesi")
        good_isins = [i for i in isins if i not in errs]
        detail = fetch_prices_waterfall(client, good_isins, CFG, today, extra_fields=PRICE_EXTRA)
        out["Fiyat_Kaynagi"] = detail
        for level, text in waterfall_summary(detail, CFG):
            rep.add(level, "fiyat kaynakları" if level == "BİLGİ" else "bugünkü fiyat", text)
        # kaynak teşhisi: fiyatı gelmeyen kaynaklarda Bloomberg ne diyor?
        diags = []
        for pcs in sources:
            col = f"{pcs}_fiyat"
            if col not in detail:
                continue
            miss = detail.loc[detail[col].isna(), "isin"].tolist()
            if not miss:
                rep.add("OK", f"kaynak {pcs}", f"{len(detail)} serinin hepsinde {pcs} fiyatı var")
                continue
            d = diagnose_source(client, miss, pcs, CFG)
            diags.append(d)
            if pcs == sources[-1]:
                rep.add("UYARI", f"kaynak {pcs}", f"{len(miss)}/{len(detail)} seride {pcs} fiyatı yok. "
                                                  + diagnosis_text(d, pcs, CFG))
            else:  # ISL1/BGN'in her seride olmaması normaldir; şelale bir sonrakine geçer
                rep.add("BİLGİ", f"kaynak {pcs}", f"{len(miss)}/{len(detail)} seride {pcs} fiyatı yok (normal "
                                                  f"olabilir; şelale sonraki kaynağa geçer). Ayrıntı: Kaynak_Teşhisi")
        if diags:
            out["Kaynak_Teşhisi"] = pd.concat(diags, ignore_index=True)
        share = float((detail["kaynak"] == sources[-1]).mean()) if len(detail) and len(sources) > 1 else 0.0
        if share > MAX_LAST_SOURCE_SHARE and today.weekday() < 5:
            rep.add("UYARI", "bayat kaynaklar",
                    f"serilerin %{100 * share:.0f}'ında {'/'.join(sources[:-1])} bugün güncellenmemiş, {sources[-1]} "
                    "kullanıldı. Piyasa kapalı değilse kaynak kodlarını kontrol edin.")
        try:
            from dibs_curve.fiyat_excel import write_price_check

            px = write_price_check(ROOT / "output" / f"fiyat_kontrol_{today.date().isoformat()}.xlsx",
                                   good_isins, CFG, detail=detail)
            rep.add("BİLGİ", "fiyat kontrol Excel'i", f"{px.name} — Bloomberg açıkken açın, 'durum' sütununa bakın")
        except Exception as e:
            rep.add("UYARI", "fiyat kontrol Excel'i", f"yazılamadı: {e}")

        det = detail.set_index("isin")
        rows = []
        for _, r in raw.iterrows():
            i = r["isin"]
            err = errs.get(i)
            d = det.loc[i] if i in det.index else {}
            rows.append({
                "isin": i, "error": err, "name": r.get("NAME"),
                "kind": _classify(r) if not err else None,
                "coupon": r.get("CPN"), "freq": r.get("CPN_FREQ"), "maturity": r.get("MATURITY"),
                "issue_date": r.get("ISSUE_DT"), "bid": d.get("alış"), "ask": d.get("satış"),
                "last": d.get("fiyat"), "volume": d.get("hacim"), "bbg_yield": d.get("YLD_YTM_MID"),
                "bbg_accrued": d.get("INT_ACC"), "bbg_settle": d.get("SETTLE_DT"), "bbg_next_cpn": d.get("NXT_CPN_DT"),
                "last_update": d.get("fiyat_tarihi"), "source": d.get("kaynak"),
                "stale_px": d.get("son_bilinen_fiyat") if d.get("kaynak") == STALE else None,
                "stale_date": d.get("son_bilinen_tarih") if d.get("kaynak") == STALE else None,
                "stale_src": d.get("son_bilinen_kaynak") if d.get("kaynak") == STALE else None,
            })
        kinds = pd.Series([x["kind"] for x in rows if x["kind"]]).value_counts().to_dict()
        rep.add("BİLGİ", "türler", ", ".join(f"{k}: {v}" for k, v in kinds.items()))

        section("4) Seri kontrolü (Bloomberg hesaplarıyla karşılaştırma)")
        out["Seri_Kontrol"] = series_checks(rep, rows, CFG, today, with_bbg=True, valor=valor)

        section("5) Çıpa (TLREF)")
        anchor_pct = None
        if not CFG.anchor_ticker:
            rep.add("UYARI", "çıpa", "settings.py'de anchor_ticker boş. Eğrinin ilk segmenti veriden tahmin edilir; "
                                     "TLREF tickerını Terminal'de bulup yazın.")
        else:
            a = client.ref([CFG.anchor_ticker], [CFG.anchor_field, "NAME"])
            if "error" in a and isinstance(a["error"].iloc[0], str):
                rep.add("HATA", "çıpa", f"{CFG.anchor_ticker} tanınmadı: {a['error'].iloc[0]}")
            else:
                v = _num(a[CFG.anchor_field].iloc[0]) if CFG.anchor_field in a else float("nan")
                if v == v and 1 <= v <= 150:
                    anchor_pct = v
                    nm = a["NAME"].iloc[0] if "NAME" in a else ""
                    rep.add("OK", "çıpa", f"{CFG.anchor_ticker} = {v:.3f}% ({nm})")
                else:
                    rep.add("UYARI", "çıpa", f"{CFG.anchor_ticker} değeri olağandışı ya da boş ({v})")

        section("6) Son 30 gün kotasyon kapsamı")
        static = fetch_static(client, good_isins, CFG)
        hist = fetch_quotes_history(client, list(static["isin"]), today - pd.Timedelta(days=45), today, CFG)
        if hist.empty:
            rep.add("HATA", "geçmiş", "geçmiş fiyat gelmedi — fiyat kaynaklarını kontrol edin")
        else:
            cov = coverage_table(hist, today, static["isin"])
            if "source" in hist:
                share = hist[hist["date"] >= today - pd.Timedelta(days=30)].groupby("isin")["source"] \
                    .agg(lambda x: ", ".join(f"{k} {v}" for k, v in x.value_counts().items()))
                cov["kaynak_gün_sayısı"] = share.reindex(cov.index)
            out["Geçmiş_Kapsama"] = cov
            zero = cov[cov["iki_yönlü_gün"] == 0]
            rep.add("UYARI" if len(zero) else "OK", "kapsam",
                    f"{len(cov)} seri; {len(zero)} seride son 30 günde hiç iki yönlü kotasyon yok"
                    if len(zero) else f"{len(cov)} serinin hepsinde iki yönlü kotasyon var")

        qd = pd.DataFrame({"date": today, "isin": [x["isin"] for x in rows if not x["error"]],
                           "bid": [_num(x["bid"]) for x in rows if not x["error"]],
                           "ask": [_num(x["ask"]) for x in rows if not x["error"]],
                           "last": [_num(x["last"]) for x in rows if not x["error"]],
                           "volume": [_num(x["volume"]) for x in rows if not x["error"]]})
        out["Eğri_Uyumu"] = curve_fit_check(rep, static, qd, anchor_pct, CFG, today, settle=valor)
    finally:
        client.close()
    return out


# ====================================================================== CSV modu
def run_csv(rep: Report, folder: Path):
    import numpy as np
    import pandas as pd

    from dibs_curve.data import load_anchor_csv, load_quotes_csv, load_static_csv
    from dibs_curve.ayarlar import apply_overrides
    from settings import CFG

    apply_overrides(CFG)

    section(f"2) CSV verisi ({folder})")
    try:
        static = load_static_csv(folder / "static.csv")
        quotes = load_quotes_csv(folder / "quotes.csv")
    except Exception as e:
        rep.add("HATA", "CSV", f"okunamadı: {e}")
        return {}
    anchor = load_anchor_csv(folder / "anchor.csv") if (folder / "anchor.csv").exists() else None
    today = quotes["date"].max()
    rep.add("OK", "CSV", f"{len(static)} seri, {quotes['date'].nunique()} gün, son tarih {today.date()}")
    last = quotes[quotes["date"] == today].set_index("isin")
    rows = []
    for r in static.itertuples(index=False):
        q = last.loc[r.isin] if r.isin in last.index else None
        if isinstance(q, pd.DataFrame):
            q = q.iloc[-1]
        rows.append({"isin": r.isin, "name": r.name, "kind": r.kind, "coupon": r.coupon, "freq": r.freq,
                     "maturity": r.maturity, "issue_date": getattr(r, "issue_date", None),
                     "bid": None if q is None else q["bid"], "ask": None if q is None else q["ask"],
                     "last": None if q is None else q["last"]})
    section("3) Seri kontrolü (son gün)")
    out = {"Seri_Kontrol": series_checks(rep, rows, CFG, today, with_bbg=False)}
    section("6) Son 30 gün kotasyon kapsamı")
    live = static[static["maturity"] > today]["isin"]  # vadesi geçmişleri sayma
    cov = coverage_table(quotes, today, live)
    out["Geçmiş_Kapsama"] = cov
    zero = cov[cov["iki_yönlü_gün"] == 0]
    rep.add("UYARI" if len(zero) else "OK", "kapsam", f"{len(zero)} seride son 30 günde iki yönlü kotasyon yok"
            if len(zero) else f"{len(cov)} serinin hepsinde iki yönlü kotasyon var")
    a = None
    if anchor is not None and len(anchor):
        s = anchor[anchor["date"] <= today]["rate"]
        a = float(s.iloc[-1]) if len(s) else None
    if a is None:
        rep.add("UYARI", "çıpa", "anchor.csv yok ya da boş")
    else:
        rep.add("OK", "çıpa", f"son değer {a:.3f}%")
    out["Eğri_Uyumu"] = curve_fit_check(rep, static, last.reset_index().assign(date=today), a, CFG, today)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="DİBS eğrisi — kurulum ve veri kontrolü")
    ap.add_argument("--csv", default=None, help="Bloomberg yerine bu klasördeki CSV'leri kontrol et")
    ap.add_argument("--out", default="output")
    args = ap.parse_args()
    rep = Report()
    print("=" * 70 + "\nDİBS eğrisi — kurulum ve veri kontrolü\n" + "=" * 70)
    if not check_environment(rep, need_blpapi=args.csv is None):
        print("\nÖnce eksik paketleri kurun (1_Paketleri_Kur.bat).")
        return 1
    import pandas as pd

    from dibs_curve.takvim import date_process

    try:
        from dibs_curve.ayarlar import apply_overrides
        from settings import CFG as _CFG

        apply_overrides(_CFG)
    except Exception:
        _CFG = None
    tp = date_process(dt.datetime.now(), _CFG)
    section("Tarih süreci")
    rep.add("BİLGİ", "tarih", f"çalıştırma {tp['çalıştırma_metin']} ({tp['çalıştırma_günü']}) -> fiyat günü "
                              f"{tp['fiyat_günü_metin']} -> valör {tp['valör_metin']}")
    for n in tp["notlar"]:
        rep.add("BİLGİ", "tarih", n)
    for n in tp["uyarılar"]:
        rep.add("UYARI", "takvim", n)
    today = pd.Timestamp(tp["fiyat_günü"])
    sheets = run_csv(rep, Path(args.csv)) if args.csv else run_bloomberg(rep, today, pd.Timestamp(tp["valör"]))

    section("Özet")
    h, w = rep.count("HATA"), rep.count("UYARI")
    if h:
        print(f"{h} HATA, {w} UYARI. Hataları düzeltmeden model doğru çalışmaz.")
    elif w:
        print(f"Hata yok, {w} UYARI. Model çalışır; uyarılara bakmanız önerilir.")
    else:
        print("Her şey yolunda.")
    try:
        from dibs_curve.report import write_excel

        out = ROOT / args.out
        out.mkdir(exist_ok=True)
        path = out / f"kontrol_{dt.date.today().isoformat()}.xlsx"
        res = pd.DataFrame(rep.rows)
        res.index.name = "sıra"
        all_sheets = {"Özet": res}
        for k, v in sheets.items():
            if v is not None and len(v):
                all_sheets[k] = v.set_index("isin") if "isin" in v.columns else v
        write_excel(path, all_sheets)
        print(f"Rapor: {path}")
    except Exception as e:  # rapor yazılamasa da ekrandaki sonuç geçerli
        print(f"(Excel raporu yazılamadı: {e})")
    return 1 if h else 0


if __name__ == "__main__":
    sys.exit(main())
