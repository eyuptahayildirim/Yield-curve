"""Bloomberg'den veri çekip eğriyi kurar, rapor üretir.

Kullanım (Bloomberg Terminal açık makinede):
    python run_bloomberg.py                 # geçmiş + bugün
    python run_bloomberg.py --no-backtest   # sadece bugünkü tablolar (daha hızlı)

Fiyatlar kaynak şelalesiyle seçilir (settings.py > price_sources, varsayılan ISL1 -> BGN -> BVAL):
bugünün satırı BDP ile (LAST_UPDATE_DT = bugün kuralı), geçmiş BDH ile. Her çalışmada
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
                            waterfall_summary, waterfall_to_quotes)
from dibs_curve.fiyat_excel import write_price_check
from dibs_curve.runner import run_all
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
        end = pd.Timestamp(now.date())
        start = end - pd.Timedelta(days=int(LOOKBACK_DAYS * 1.5) + 30)
        hist = fetch_quotes_history(client, list(static["isin"]), start, end - pd.Timedelta(days=1), CFG)
        detail = fetch_prices_waterfall(client, list(static["isin"]), CFG, end)
        anchor = fetch_anchor_history(client, start, end, CFG)
    finally:
        client.close()
    if end.weekday() < 5:
        quotes = pd.concat([hist[hist["date"] < end], waterfall_to_quotes(detail, end)], ignore_index=True)
    else:
        quotes = hist
        print("Hafta sonu: bugünün satırı eklenmedi, son iş günü kullanılıyor.")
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
            panel_extra={"fiyat_secimi": detail})
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
