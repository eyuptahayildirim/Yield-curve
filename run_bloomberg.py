"""Bloomberg'den veri çekip eğriyi kurar, rapor üretir.

Kullanım (Bloomberg Terminal açık makinede):
    python run_bloomberg.py                 # geçmiş + bugün
    python run_bloomberg.py --no-backtest   # sadece bugünkü tablolar (daha hızlı)

Fiyatlar kaynak şelalesiyle seçilir (settings.py > price_sources, varsayılan ISL1 -> BGN -> BVAL):
fiyat gününün satırı BDP ile (LAST_UPDATE_DT = fiyat günü kuralı), geçmiş BDH ile. Fiyat günü =
çalıştırma günü ya da (hafta sonu/tatilde) son iş günü; valör = sonraki ilk iş günü (Türkiye takvimi,
tatiller.csv). Her çalışmada
output/fiyat_kontrol_<tarih>.xlsx de yazılır: Python'un seçtiği fiyatlar + aynı kuralı uygulayan
canlı BDP formülleri (elle kontrol için).
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pandas as pd

from dibs_curve.bbg import (BloombergClient, IdentifierError, fetch_anchor_history, fetch_prices_waterfall,
                            fetch_quotes_history, fetch_static, identifier_help, resolve_ids, resolve_template,
                            waterfall_summary, waterfall_to_quotes, annotate_yield_quotes)
from dibs_curve.fiyat_excel import write_price_check
from dibs_curve.runner import run_all
from dibs_curve.takvim import date_process, fmt, get_calendar
from dibs_curve.universe import load_universe, universe_source
from dibs_curve.ayarlar import apply_overrides
from settings import CFG, LOOKBACK_DAYS, load_optional_inputs

LOOKBACK_DAYS = apply_overrides(CFG, LOOKBACK_DAYS)  # panelden (ayarlar.json) değiştirilen ayarlar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="(eski seçenek; artık bugün her zaman BDP ile çekilir)")
    ap.add_argument("--no-backtest", action="store_true")
    ap.add_argument("--out", default="output")
    ap.add_argument("--data", default="data", help="çekilen verinin CSV olarak saklanacağı klasör")
    args = ap.parse_args()

    ids = load_universe()
    now = dt.datetime.now()
    cal = get_calendar()
    tp = date_process(now, CFG, cal)
    price_day = pd.Timestamp(tp["fiyat_günü"])
    valor = pd.Timestamp(tp["valör"])
    print(f"Tarih: çalıştırma {tp['çalıştırma_metin']} ({tp['çalıştırma_günü']}) -> fiyat günü {tp['fiyat_günü_metin']}"
          f" -> valör {tp['valör_metin']}")
    for n in tp["notlar"] + tp["uyarılar"]:
        print("  " + n)
    print(f"{len(ids)} kâğıt ({universe_source()}); fiyat kaynağı sırası: {' -> '.join(CFG.sources())} ...")
    client = BloombergClient(CFG.bbg_host, CFG.bbg_port)
    try:
        res = resolve_template(client, ids, CFG)
        if res["template"] is None:
            print("\nHATA: " + identifier_help(res, CFG))
            return 1
        isins = resolve_ids(client, ids, CFG)  # model ISIN'le çalışır; Bloomberg'e kimlikle gidilir
        try:
            static = fetch_static(client, isins, CFG)
        except IdentifierError as e:
            print(f"\nHATA: {e}\n{identifier_help(res, CFG)}")
            return 1
        print(static["kind"].value_counts().to_string())
        end = price_day
        start = end - pd.Timedelta(days=int(LOOKBACK_DAYS * 1.5) + 30)
        hist = fetch_quotes_history(client, list(static["isin"]), start, end - pd.Timedelta(days=1), CFG)
        detail = fetch_prices_waterfall(client, list(static["isin"]), CFG, end)  # 'güncel' = fiyat günü
        anchor = fetch_anchor_history(client, start, end, CFG)
        bbg_settle = bloomberg_settle(client, static)
    finally:
        client.close()
    if bbg_settle is not None:
        tp["valör_bloomberg"] = bbg_settle.date().isoformat()
        if bbg_settle != valor:
            msg = (f"Bloomberg'in valörü (SETTLE_DT) {fmt(bbg_settle)}, takvimin valörü {fmt(valor)}. "
                   f"Model {fmt(valor)} kullanıyor. Tatil listesi eksik/fazlaysa panel > Takvim; Bloomberg'in valör "
                   f"kuralı farklıysa panel > Ayarlar > Valör gecikmesi.")
            tp["uyarılar"].append(msg)
            print("UYARI: " + msg)
    # tatil/hafta sonu satırları (Bloomberg bazı kaynaklarda taşınmış fiyat döndürebilir) geçmişten çıkar
    hist = hist[hist["date"].map(cal.is_business_day)] if len(hist) else hist
    quotes = pd.concat([hist[hist["date"] < end], waterfall_to_quotes(detail, end)], ignore_index=True)
    if price_day.normalize() != pd.Timestamp(now.date()):
        print(f"Bugün iş günü değil: fiyatlar {fmt(price_day)} gününden, valör {fmt(valor)}.")
    detail = annotate_yield_quotes(detail, static, valor, CFG)
    for level, text in waterfall_summary(detail, CFG):
        print(("UYARI: " if level == "UYARI" else "Bugün — ") + text)
    if "source" in hist and len(hist):
        print("Geçmişte kaynak payları: " + ", ".join(f"{k}: %{100 * v:.0f}" for k, v in
                                                     hist["source"].value_counts(normalize=True).items()))

    data = Path(args.data)
    data.mkdir(exist_ok=True)
    static.to_csv(data / "static.csv", index=False)
    quotes.to_csv(data / "quotes.csv", index=False)
    anchor.to_csv(data / "anchor.csv", index=False)
    detail.to_csv(data / f"fiyat_secimi_{end.date().isoformat()}.csv", index=False)
    n_yq = int((detail["kotasyon"] == "basit faiz").sum()) if "kotasyon" in detail else 0
    if n_yq:
        print(f"Bilgi: {n_yq} bonoda kaynak fiyat yerine basit faiz veriyor; fiyata çevrildi (Fiyat_Kontrol'de 'kotasyon').")
    try:
        px = write_price_check(Path(args.out) / f"fiyat_kontrol_{end.date().isoformat()}.xlsx", list(detail["isin"]),
                               CFG, detail=detail, run_time=now)
        print(f"Fiyat kontrol Excel'i: {px}")
    except Exception as e:  # kontrol dosyası yazılamasa da model çalışsın
        print(f"(Fiyat kontrol Excel'i yazılamadı: {e})")
    if anchor.empty:
        print("UYARI: çıpa (TLREF) verisi yok — settings.py'de anchor_ticker'ı doldurun.")

    events, scenarios = load_optional_inputs()
    run_all(static, quotes, anchor if len(anchor) else None, CFG, args.out, LOOKBACK_DAYS,
            do_backtest=not args.no_backtest, events=events, scenarios=scenarios,
            panel_extra={"fiyat_secimi": detail}, asof_settle=valor, tarih=tp)
    return 0


def bloomberg_settle(client, static) -> pd.Timestamp | None:
    """Bloomberg'in bugünkü valörü (SETTLE_DT) — takvimle karşılaştırmak için; alınamazsa None."""
    try:
        bench = [i for i in CFG.benchmark_isins if i in set(static["isin"])] or list(static["isin"][:1])
        raw = client.ref([CFG.sec_id(bench[0], CFG.static_source)], ["SETTLE_DT"])
        v = raw["SETTLE_DT"].iloc[0] if "SETTLE_DT" in raw.columns and len(raw) else None
        return pd.Timestamp(v).normalize() if v is not None and not pd.isna(v) else None
    except Exception:
        return None


if __name__ == "__main__":
    import sys

    sys.exit(main())
