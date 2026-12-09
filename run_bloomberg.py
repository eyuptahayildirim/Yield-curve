"""Bloomberg'den veri çekip eğriyi kurar, rapor üretir.

Kullanım (Bloomberg Terminal açık makinede):
    python run_bloomberg.py                 # gün sonu verisiyle
    python run_bloomberg.py --live          # bugünü anlık BDP kotasyonlarıyla
    python run_bloomberg.py --no-backtest   # sadece bugünkü tablolar (daha hızlı)
"""
from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pandas as pd

from dibs_curve.bbg import (BloombergClient, fetch_anchor_history, fetch_quotes_history, fetch_quotes_live,
                            fetch_static)
from dibs_curve.runner import run_all
from settings import CFG, LOOKBACK_DAYS, load_optional_inputs, load_universe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="bugünün satırını anlık kotasyonlarla oluştur")
    ap.add_argument("--no-backtest", action="store_true")
    ap.add_argument("--out", default="output")
    ap.add_argument("--data", default="data", help="çekilen verinin CSV olarak saklanacağı klasör")
    args = ap.parse_args()

    isins = load_universe()
    print(f"{len(isins)} ISIN okunuyor ...")
    client = BloombergClient(CFG.bbg_host, CFG.bbg_port)
    try:
        static = fetch_static(client, isins, CFG)
        print(static["kind"].value_counts().to_string())
        end = pd.Timestamp(dt.date.today())
        start = end - pd.Timedelta(days=int(LOOKBACK_DAYS * 1.5) + 30)
        quotes = fetch_quotes_history(client, list(static["isin"]), start, end, CFG)
        if args.live:
            live = fetch_quotes_live(client, list(static["isin"]), CFG, end)
            quotes = pd.concat([quotes[quotes["date"] < end], live], ignore_index=True)
        anchor = fetch_anchor_history(client, start, end, CFG)
    finally:
        client.close()

    data = Path(args.data)
    data.mkdir(exist_ok=True)
    static.to_csv(data / "static.csv", index=False)
    quotes.to_csv(data / "quotes.csv", index=False)
    anchor.to_csv(data / "anchor.csv", index=False)
    if anchor.empty:
        print("UYARI: çıpa (TLREF) verisi yok — settings.py'de anchor_ticker'ı doldurun.")

    events, scenarios = load_optional_inputs()
    run_all(static, quotes, anchor if len(anchor) else None, CFG, args.out, LOOKBACK_DAYS,
            do_backtest=not args.no_backtest, events=events, scenarios=scenarios)


if __name__ == "__main__":
    main()
