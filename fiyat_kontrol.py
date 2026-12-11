"""Fiyat kontrol Excel'i üretir.

    python fiyat_kontrol.py             Bloomberg'den bugünün fiyatlarını kaynak şelalesiyle çeker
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
    """Var olan şablondaki ISIN'ler ve C5 formülü (biçim kontrolü için)."""
    from openpyxl import load_workbook

    ws = load_workbook(path)["Fiyat_Kontrol"]
    isins = [str(r[0]).strip() for r in ws.iter_rows(min_row=5, max_col=1, values_only=True) if r[0]]
    return isins, str(ws["C5"].value or "")


def write_template(force: bool = False) -> int:
    from dibs_curve.fiyat_excel import excel_sec_expr, write_price_check
    from settings import CFG, load_universe

    try:
        isins = load_universe()
    except Exception:
        isins = []
    if TEMPLATE_FILE.exists() and not force:
        try:
            old_isins, c5 = _existing_template(TEMPLATE_FILE)
        except Exception:
            print(f"{TEMPLATE_FILE.name} okunamadı; dokunulmadı.")
            return 0
        expected = excel_sec_expr(CFG.sec_template, "$A5", (CFG.sources() or [CFG.static_source])[0])
        if expected in c5:
            print(f"{TEMPLATE_FILE.name} güncel; dokunulmadı (yeniden üretmek için --uzerine-yaz).")
            return 0
        # kimlik formatı değişmiş: sizin ISIN'leriniz korunarak yeniden üretilir, eskisi yedeklenir
        backup = TEMPLATE_FILE.with_name("Fiyat_Kontrol.eski.xlsx")
        TEMPLATE_FILE.replace(backup)
        isins = old_isins
        print(f"{TEMPLATE_FILE.name} eski kimlik formatıyla yazılmıştı; {len(isins)} ISIN korunarak yeniden "
              f"üretildi (eskisi: {backup.name}).")
    write_price_check(TEMPLATE_FILE, isins, CFG, detail=None, extra_rows=TEMPLATE_EXTRA_ROWS)
    print(f"Şablon yazıldı: {TEMPLATE_FILE}  ({len(isins)} ISIN, {TEMPLATE_EXTRA_ROWS} boş satır)")
    return 0


def summarize(detail) -> None:
    counts = detail["kaynak"].value_counts()
    print("Seçilen kaynaklar: " + ", ".join(f"{k}: {v}" for k, v in counts.items()))
    yok = detail[detail["kaynak"] == "YOK"]
    if len(yok):
        print(f"UYARI: {len(yok)} seride hiçbir kaynakta fiyat yok: {', '.join(yok['isin'][:10])}"
              f"{' ...' if len(yok) > 10 else ''}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Fiyat kontrol Excel'i")
    ap.add_argument("--sablon", action="store_true", help="Bloomberg'siz, yalnızca formüllü şablon")
    ap.add_argument("--uzerine-yaz", action="store_true", help="şablon varsa üzerine yaz")
    ap.add_argument("--out", default="output")
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    if a.sablon:
        return write_template(a.uzerine_yaz)

    from dibs_curve.bbg import BloombergClient, fetch_prices_waterfall, identifier_help, resolve_template
    from dibs_curve.fiyat_excel import write_price_check
    from settings import CFG, load_universe

    isins = load_universe()
    if not isins:
        print("universe.csv boş — her satıra bir ISIN yazın.")
        return 1
    now = dt.datetime.now()
    print(f"{len(isins)} ISIN, kaynak sırası: {' -> '.join(CFG.sources())} ...")
    client = BloombergClient(CFG.bbg_host, CFG.bbg_port)
    try:
        res = resolve_template(client, isins, CFG)
        if res["template"] is None:
            print("\nHATA: " + identifier_help(res, CFG))
            return 1
        detail = fetch_prices_waterfall(client, isins, CFG, now.date())
    finally:
        client.close()
    summarize(detail)
    data = ROOT / a.data
    data.mkdir(exist_ok=True)
    detail.to_csv(data / f"fiyat_secimi_{now.date().isoformat()}.csv", index=False)
    path = write_price_check(ROOT / a.out / f"fiyat_kontrol_{now.date().isoformat()}.xlsx", isins, CFG,
                             detail=detail, run_time=now)
    print(f"Excel: {path}")
    print("Bloomberg açıkken Excel'de açın; 'durum' sütunu Python ile Excel'i karşılaştırır.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
