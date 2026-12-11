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


def write_template(force: bool = False) -> int:
    from dibs_curve.fiyat_excel import write_price_check
    from settings import CFG, load_universe

    if TEMPLATE_FILE.exists() and not force:
        print(f"{TEMPLATE_FILE.name} zaten var; dokunulmadı (yeniden üretmek için --uzerine-yaz).")
        return 0
    try:
        isins = load_universe()
    except Exception:
        isins = []
    write_price_check(TEMPLATE_FILE, isins, CFG, detail=None, extra_rows=TEMPLATE_EXTRA_ROWS)
    print(f"Şablon yazıldı: {TEMPLATE_FILE}  ({len(isins)} ISIN universe.csv'den, "
          f"{TEMPLATE_EXTRA_ROWS} boş satır)")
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
