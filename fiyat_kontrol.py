"""Fiyat kontrol Excel'i üretir.

    python fiyat_kontrol.py             Bloomberg'den fiyat gününün (hafta sonu: son iş günü) fiyatlarını kaynak şelalesiyle çeker
                                        (ISL1 -> BGN -> BVAL) ve output/fiyat_kontrol_<tarih>.xlsx yazar:
                                        Python'un seçimi + aynı kuralı uygulayan canlı BDP formülleri.
    python fiyat_kontrol.py --sablon    Bloomberg'siz: yalnızca formüllü Fiyat_Kontrol.xlsx şablonu
                                        (A sütununa ISIN yazarak elle kontrol için). Var olanın
                                        üzerine yazmaz; --uzerine-yaz ile yazar.
Windows: 4_Fiyat_Kontrol.bat
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

TEMPLATE_FILE = ROOT / "Fiyat_Kontrol.xlsx"
TEMPLATE_EXTRA_ROWS = 300


def _existing_template(path: Path):
    """Var olan şablondaki kimlikler ve düzeni güncel mi (dosya özelliklerindeki sürüm)."""
    from openpyxl import load_workbook

    from dibs_curve.fiyat_excel import LAYOUT_VERSION

    wb = load_workbook(path)
    ws = wb["Fiyat_Kontrol"]
    current = (wb.properties.keywords or "") == LAYOUT_VERSION
    start = 6 if ws["A2"].value == "Kimlik biçimi" else 5
    ids = [str(r[0]).strip() for r in ws.iter_rows(min_row=start, max_col=1, values_only=True) if r[0]]
    return ids, current


def write_template(force: bool = False) -> int:
    from dibs_curve.fiyat_excel import write_price_check
    from dibs_curve.universe import load_universe
    from dibs_curve.ayarlar import apply_overrides
    from settings import CFG

    apply_overrides(CFG)

    try:
        isins = load_universe()
    except Exception:
        isins = []
    if TEMPLATE_FILE.exists() and not force:
        try:
            old_isins, current = _existing_template(TEMPLATE_FILE)
        except Exception:
            print(f"{TEMPLATE_FILE.name} okunamadı; dokunulmadı.")
            return 0
        if current:
            print(f"{TEMPLATE_FILE.name} güncel; dokunulmadı (yeniden üretmek için --uzerine-yaz).")
            return 0
        # eski düzen: yeni düzende yeniden üretilir, eskisi yedeklenir. BOND.xlsx varsa kimlikler oradan,
        # yoksa eski dosyadaki A sütunu korunur.
        from dibs_curve.universe import BOND_FILE

        backup = TEMPLATE_FILE.with_name("Fiyat_Kontrol.eski.xlsx")
        TEMPLATE_FILE.replace(backup)
        if not BOND_FILE.exists():
            isins = old_isins
        print(f"{TEMPLATE_FILE.name} eski düzendeydi; {len(isins)} kimlikle yeniden üretildi (eskisi: {backup.name}).")
    write_price_check(TEMPLATE_FILE, isins, CFG, detail=None, extra_rows=TEMPLATE_EXTRA_ROWS)
    print(f"Şablon yazıldı: {TEMPLATE_FILE}  ({len(isins)} kimlik, {TEMPLATE_EXTRA_ROWS} boş satır)")
    return 0


def summarize(detail, cfg) -> None:
    from dibs_curve.bbg import waterfall_summary

    for level, text in waterfall_summary(detail, cfg):
        print(("UYARI: " if level == "UYARI" else "") + text)


def main() -> int:
    ap = argparse.ArgumentParser(description="Fiyat kontrol Excel'i")
    ap.add_argument("--sablon", action="store_true", help="Bloomberg'siz, yalnızca formüllü şablon")
    ap.add_argument("--uzerine-yaz", action="store_true", help="şablon varsa üzerine yaz")
    ap.add_argument("--out", default="output")
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    if a.sablon:
        return write_template(a.uzerine_yaz)

    from dibs_curve.bbg import (BloombergClient, annotate_yield_quotes, fetch_prices_waterfall, fetch_static,
                                identifier_help, resolve_ids, resolve_template)
    from dibs_curve.takvim import date_process
    from dibs_curve.fiyat_excel import write_price_check
    from dibs_curve.universe import load_universe, universe_source
    from dibs_curve.ayarlar import apply_overrides
    from settings import CFG

    apply_overrides(CFG)

    ids = load_universe()
    if not ids:
        print(f"{universe_source()} boş — A sütununa (A1 başlık) Bloomberg kimliklerini yazın.")
        return 1
    now = dt.datetime.now()
    tp = date_process(now, CFG)
    print(f"Fiyat günü {tp['fiyat_günü_metin']} (çalıştırma {tp['çalıştırma_metin']}, {tp['çalıştırma_günü']}), "
          f"valör {tp['valör_metin']}")
    print(f"{len(ids)} kâğıt ({universe_source()}), kaynak sırası: {' -> '.join(CFG.sources())} ...")
    client = BloombergClient(CFG.bbg_host, CFG.bbg_port)
    try:
        res = resolve_template(client, ids, CFG)
        if res["template"] is None:
            print("\nHATA: " + identifier_help(res, CFG))
            return 1
        isins = resolve_ids(client, ids, CFG)
        detail = fetch_prices_waterfall(client, isins, CFG, tp["fiyat_günü"])
        try:  # bonolarda basit faiz kotasyonunu işaretlemek için vade/kupon
            detail = annotate_yield_quotes(detail, fetch_static(client, isins, CFG), tp["valör"], CFG)
        except Exception as e:
            print(f"(Kotasyon türü kontrol edilemedi: {e})")
    finally:
        client.close()
    summarize(detail, CFG)
    data = ROOT / a.data
    data.mkdir(exist_ok=True)
    day = tp["fiyat_günü"]
    detail.to_csv(data / f"fiyat_secimi_{day}.csv", index=False)
    path = write_price_check(ROOT / a.out / f"fiyat_kontrol_{day}.xlsx", isins, CFG,
                             detail=detail, run_time=now)
    print(f"Excel: {path}")
    print("Bloomberg açıkken Excel'de açın; 'durum' sütunu Python ile Excel'i karşılaştırır.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
