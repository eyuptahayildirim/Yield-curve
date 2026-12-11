"""CSV'den çalıştırma (Bloomberg Excel eklentisiyle dışa aktarılmış veri ya da run_bloomberg.py'nin
kaydettiği data/ klasörü).

    python run_csv.py --data data --out output

Beklenen dosyalar:
    static.csv : isin,name,coupon,freq,maturity,issue_date,kind,amt_out
                 kind ∈ FIXED / ZERO / CPI / FLOAT ; coupon = yıllık % ; freq = yıllık kupon sayısı
    quotes.csv : date,isin,bid,ask,last,volume      (temiz fiyat, 100 nominal)
    anchor.csv : date,rate                           (gecelik TLREF, %, isteğe bağlı)
"""
from __future__ import annotations

import argparse
from pathlib import Path

from dibs_curve.data import load_anchor_csv, load_quotes_csv, load_static_csv
from dibs_curve.runner import run_all
from dibs_curve.ayarlar import apply_overrides
from settings import CFG, LOOKBACK_DAYS, load_optional_inputs

LOOKBACK_DAYS = apply_overrides(CFG, LOOKBACK_DAYS)  # panelden (ayarlar.json) değiştirilen ayarlar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="output")
    ap.add_argument("--no-backtest", action="store_true")
    args = ap.parse_args()
    d = Path(args.data)
    static = load_static_csv(d / "static.csv")
    quotes = load_quotes_csv(d / "quotes.csv")
    anchor = load_anchor_csv(d / "anchor.csv") if (d / "anchor.csv").exists() else None
    if anchor is not None and anchor.empty:
        anchor = None
    events, scenarios = load_optional_inputs()
    run_all(static, quotes, anchor, CFG, args.out, LOOKBACK_DAYS, do_backtest=not args.no_backtest,
            events=events, scenarios=scenarios)


if __name__ == "__main__":
    main()
