"""Takip edilebilir P&L sayfası (tek dosya HTML, internet gerektirmez).

Sayfa `refresh_seconds` aralıkla kendini yeniler; sanal trade çalışırken
tarayıcıda açık bırakılırsa güncel kalır. Yanında CSV'ler de yazılır.
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path

import pandas as pd

from ..config import Config
from ..trading.ledger import Ledger
from .metrics import summary

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--fg:#1d1d1f;--mut:#6b6b70;--line:#e3e3e0;--pos:#1a7f4b;--neg:#c0392b;--acc:#2f5bd3}
@media (prefers-color-scheme:dark){:root{--bg:#141416;--card:#1e1e21;--fg:#ececef;--mut:#9a9aa2;--line:#2e2e33;--pos:#3ccf7f;--neg:#ff6b5e;--acc:#7c9cff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:20px 16px}h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:24px 0 8px}
.mut{color:var(--mut)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
.k{font-size:12px;color:var(--mut)}.v{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}
.pos{color:var(--pos)}.neg{color:var(--neg)}svg{width:100%;height:auto;display:block}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:13px}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}th{color:var(--mut);font-weight:500}
td:first-child,th:first-child{text-align:left}.scroll{overflow-x:auto}
.bar{height:8px;background:var(--line);border-radius:4px;overflow:hidden}.bar>i{display:block;height:100%;background:var(--acc)}
.rec{display:grid;grid-template-columns:auto 1fr;gap:6px 18px;align-items:center}
.big{font-size:34px;font-weight:700;letter-spacing:.5px}.al{color:var(--pos)}.sat{color:var(--neg)}.bekle{color:var(--mut)}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px}.kv div{font-variant-numeric:tabular-nums}
.banner{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--acc);padding:8px 12px;border-radius:6px;margin:10px 0}
"""


def _fmt(x, d=2, sign=False):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{x:+,.{d}f}" if sign else f"{x:,.{d}f}"


def _cls(x):
    return "" if x is None or (isinstance(x, float) and math.isnan(x)) or x == 0 else ("pos" if x > 0 else "neg")


def _line_svg(s: pd.Series, w=1000, h=260) -> str:
    if len(s) < 2:
        return "<p class='mut'>Henüz veri yok.</p>"
    step = max(1, len(s) // 1200)
    s = s.iloc[::step]
    lo, hi = float(s.min()), float(s.max())
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    xs = [40 + i * (w - 50) / (len(s) - 1) for i in range(len(s))]
    ys = [10 + (hi - v) * (h - 40) / (hi - lo) for v in s.values]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    y0 = 10 + (hi - 0) * (h - 40) / (hi - lo) if lo < 0 < hi else None
    zero = f"<line x1='40' x2='{w-10}' y1='{y0:.1f}' y2='{y0:.1f}' stroke='var(--mut)' stroke-dasharray='3 3' stroke-width='1'/>" if y0 else ""
    labels = "".join(
        f"<text x='{xs[i]:.0f}' y='{h-8}' font-size='11' fill='var(--mut)' text-anchor='middle'>{s.index[i]:%d.%m}</text>"
        for i in range(0, len(s), max(1, len(s) // 6)))
    yl = (f"<text x='36' y='16' font-size='11' fill='var(--mut)' text-anchor='end'>{hi:,.0f}</text>"
          f"<text x='36' y='{h-30}' font-size='11' fill='var(--mut)' text-anchor='end'>{lo:,.0f}</text>")
    return (f"<svg viewBox='0 0 {w} {h}' role='img' aria-label='Kümülatif P&L'>{zero}{yl}"
            f"<polyline fill='none' stroke='var(--acc)' stroke-width='2' points='{pts}'/>{labels}</svg>")


def _bars_svg(daily: pd.DataFrame, w=1000, h=180, col="realized_usd", unit="USD", target=None) -> str:
    if daily.empty:
        return "<p class='mut'>Henüz kapanmış işlem yok.</p>"
    v = daily[col].to_numpy()
    m = max(abs(v).max(), target or 0, 1e-9)
    bw = (w - 50) / len(v)
    mid = h / 2
    out = [f"<line x1='40' x2='{w-10}' y1='{mid}' y2='{mid}' stroke='var(--line)'/>",
           f"<text x='36' y='14' font-size='11' fill='var(--mut)' text-anchor='end'>{m:,.0f}</text>",
           f"<text x='36' y='{h-4}' font-size='11' fill='var(--mut)' text-anchor='end'>-{m:,.0f}</text>"]
    for i, (d, x) in enumerate(zip(daily["date"], v)):
        bh = abs(x) / m * (mid - 10)
        y = mid - bh if x >= 0 else mid
        col = "var(--pos)" if x >= 0 else "var(--neg)"
        out.append(f"<rect x='{40 + i*bw + bw*0.15:.1f}' y='{y:.1f}' width='{bw*0.7:.1f}' height='{max(bh,0.5):.1f}' fill='{col}'><title>{d}: {x:+,.1f} {unit}</title></rect>")
    if target:
        yt = mid - target / m * (mid - 10)
        out.append(f"<line x1='40' x2='{w-10}' y1='{yt:.1f}' y2='{yt:.1f}' stroke='var(--acc)' stroke-dasharray='5 4'/>"
                   f"<text x='{w-12}' y='{yt-4:.1f}' font-size='11' fill='var(--acc)' text-anchor='end'>hedef {target:.0f} {unit}</text>")
    return f"<svg viewBox='0 0 {w} {h}' role='img' aria-label='Günlük P&L'>{''.join(out)}</svg>"


def _table(df: pd.DataFrame) -> str:
    if df.empty:
        return "<p class='mut'>Kayıt yok.</p>"
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    body = []
    for _, r in df.iterrows():
        cells = []
        for c, v in r.items():
            if isinstance(v, pd.Timestamp):
                v = f"{v:%Y-%m-%d %H:%M}"
            cl = _cls(v) if c in ("pnl_usd", "pips", "realized_usd") and isinstance(v, (int, float)) else ""
            cells.append(f"<td class='{cl}'>{html.escape(str(v))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def _model_section(model_report: dict | None) -> str:
    if not model_report:
        return ""
    rows = []
    for split in ("train", "test"):
        for name, label in (("qcog", "kuantum"), ("logistic", "lojistik (klasik)"),
                            ("logistic_order", "sıralı lojistik (klasik + sıra)")):
            if name not in model_report[split]:
                continue
            m = model_report[split][name]
            rows.append({"set": split, "model": label,
                         "isabet": f"{m['accuracy']:.3f}", "log_loss": f"{m['log_loss']:.4f}", "AUC": f"{m['auc']:.3f}",
                         "sinyal payı": f"{m['signal_share']:.2f}", "sinyalde isabet": f"{m['hit_rate_on_signal']:.3f}"})
    od = model_report["order_diagnostics"]
    return (f"<h2>Model (test dönemi dahil)</h2>{_table(pd.DataFrame(rows))}"
            f"<p class='mut'>Sıra etkisi: aynı olaylar ters sırayla gelseydi olasılık ortalama "
            f"{od['mean_abs_order_effect']*100:.2f} puan değişirdi. Sıradan bağımsız (klasik) ortalamaya göre girişim farkı: "
            f"{od['mean_abs_interference']*100:.2f} puan.</p>{_qq_section(model_report.get('qq_test'))}")


def _qq_section(qq: dict | None) -> str:
    if not qq:
        return ""
    if not qq["pairs"]:
        return "<h2>QQ eşitliği testi</h2><p class='mut'>Yeterli olay çifti yok.</p>"
    return ("<h2>QQ eşitliği testi</h2><p class='mut'>|q_z| ≥ 2 ise sıra etkisi projeksiyon (kuantum) modeliyle açıklanamaz. "
            "Sıra etkisi anlamlı (|order_z| ≥ 2) ve |q_z| &lt; 2 ise QQ ile uyumludur, ama piyasada olay sırası rastgele "
            "atanmadığı için bu tek başına kuantum yapının kanıtı değildir; klasik sentetik veride de birkaç çift bu sonucu verir.</p>"
            + _table(pd.DataFrame(qq["pairs"])))


def _local(ts, tz: str) -> str:
    if ts is None or ts == "" or (isinstance(ts, float) and math.isnan(ts)):
        return "–"
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t
    return f"{t.tz_convert(tz):%d.%m %H:%M}"


def _rec_card(rec: dict | None, tz: str) -> str:
    if not rec:
        return ""
    a = rec["action"]
    cls = {"AL": "al", "SAT": "sat"}.get(a, "bekle")
    label = {"AL": "AL (LONG EURUSD)", "SAT": "SAT (SHORT EURUSD)", "POZİSYONDA": "POZİSYONDA", "BEKLE": "BEKLE"}[a]
    rows = ""
    if rec.get("entry"):
        rows = (f"<div><span class='k'>Giriş</span><br>{rec['entry']:.5f}</div>"
                f"<div><span class='k'>Stop loss</span><br><span class='neg'>{rec['stop_loss']:.5f}</span> "
                f"<span class='mut'>({rec['sl_pips']:.0f} pip)</span></div>"
                f"<div><span class='k'>Take profit</span><br><span class='pos'>{rec['take_profit']:.5f}</span> "
                f"<span class='mut'>({rec['tp_pips']:.0f} pip)</span></div>"
                f"<div><span class='k'>En geç kapanış</span><br>{_local(rec['valid_until'], tz)}</div>")
    return (f"<div class='card rec'><div><div class='k'>Öneri · {_local(rec['ts'], tz)}</div>"
            f"<div class='big {cls}'>{html.escape(label)}</div>"
            f"<div class='mut'>P(yukarı) {rec['p_up']:.3f} · {html.escape(rec.get('reason') or '')}</div></div>"
            f"<div class='kv'>{rows}</div></div>")


def _depth_card(depth: dict | None) -> str:
    if not depth:
        return ""
    v = depth["imb_top"]
    pct = (v + 1) * 50
    side = "alıcı (bid) ağır" if v > 0.1 else "satıcı (ask) ağır" if v < -0.1 else "dengeli"
    return (f"<div class='card'><div class='k'>GS derinlik dengesizliği (ilk seviyeler, {html.escape(depth['source'])})</div>"
            f"<div class='v {_cls(v)}'>{v:+.2f} <span class='mut' style='font-size:13px'>{side}</span></div>"
            f"<div class='bar' style='margin-top:8px'><i style='width:{pct:.0f}%'></i></div></div>")


def write_report(ledger: Ledger, cfg: Config, last_ts=None, last_mid=None,
                 model_report: dict | None = None, title_note: str = "", extra: dict | None = None) -> Path:
    extra = extra or {}
    tz = cfg.report.display_timezone
    out = Path(cfg.report.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    s = summary(ledger, cfg, last_ts, last_mid)
    eq = ledger.equity_df()
    daily = ledger.daily_df()
    trades = ledger.trades_df()

    trades.to_csv(out / "trades.csv", index=False)
    daily.to_csv(out / "daily_pnl.csv", index=False)
    (out / "summary.json").write_text(json.dumps(s, indent=2, default=str))
    if extra.get("signals") is not None:
        pd.DataFrame(extra["signals"]).to_csv(out / "signals.csv", index=False)

    tgt = s["daily_target_pips"]
    today_tot = s["today_pips"] + s["open_pips"]
    tgt_pct = max(0.0, min(today_tot / tgt * 100, 100)) if tgt else 0
    pos = s["open_position"]
    pos_txt = (f"{pos['side']} {pos['qty_eur']:,.0f} EUR @ {pos['entry_px']:.5f} · SL {pos['sl_px']:.5f} · TP {pos['tp_px']:.5f}"
               f" · {s['open_pips']:+.1f} pip ({_local(pos['entry_ts'], tz)})" if pos else "Pozisyon yok")
    cards = [
        ("Toplam P&L (USD)", _fmt(s["total_pnl_usd"], 0, True), _cls(s["total_pnl_usd"])),
        ("Toplam pip (kapanan)", _fmt(s["total_pips"], 1, True), _cls(s["total_pips"])),
        ("Bugün (USD)", _fmt(s["today_realized_usd"] + s["unrealized_pnl_usd"], 0, True),
         _cls(s["today_realized_usd"] + s["unrealized_pnl_usd"])),
        ("Açık pozisyon K/Z (USD)", _fmt(s["unrealized_pnl_usd"], 0, True), _cls(s["unrealized_pnl_usd"])),
        ("İşlem sayısı", f"{s['trades']}", ""),
        ("Kazanma oranı", _fmt(s["win_rate"] * 100 if s["trades"] else float("nan"), 1) + "%", ""),
        ("Ort. pip / işlem", _fmt(s["avg_pips"], 1, True), _cls(s["avg_pips"])),
        ("Ort. pip / gün", _fmt(s["avg_daily_pips"], 1, True), _cls(s["avg_daily_pips"])),
        (f"Hedefe ulaşılan gün ({tgt:.0f} pip)", f"{s['days_target_hit']} / {s['days']}", ""),
        ("Ort. süre (dk)", _fmt(s["avg_hold_min"], 0), ""),
        ("Maks. düşüş (USD)", _fmt(s["max_drawdown_usd"], 0), "neg" if s["max_drawdown_usd"] < 0 else ""),
        ("Profit factor", _fmt(s["profit_factor"], 2), ""),
        ("Sharpe (yıllık)", _fmt(s["sharpe_daily_ann"], 2), ""),
        ("Komisyon (USD)", _fmt(s["fees_usd"], 0), ""),
    ]
    cards_html = "".join(f"<div class='card'><div class='k'>{k}</div><div class='v {c}'>{v}</div></div>" for k, v, c in cards)
    pnl_curve = eq["equity_usd"] - ledger.start_cash if len(eq) else pd.Series(dtype=float)
    last_tr = trades.tail(cfg.report.last_trades).iloc[::-1] if len(trades) else trades
    if len(last_tr):
        last_tr = last_tr.assign(entry_ts=last_tr["entry_ts"].map(lambda t: _local(t, tz)),
                                 exit_ts=last_tr["exit_ts"].map(lambda t: _local(t, tz)))
    sig = pd.DataFrame(extra.get("signals") or [])
    sig_html = ""
    if len(sig):
        sig = sig.iloc[::-1].head(20)
        sig = pd.DataFrame({"zaman": sig["ts"].map(lambda t: _local(t, tz)), "öneri": sig["action"],
                            "giriş": sig["entry"], "stop": sig["stop_loss"], "kâr al": sig["take_profit"],
                            "P(yukarı)": sig["p_up"], "uygulandı": sig["executed"].map({True: "evet", False: "hayır"}),
                            "not": sig["rejected"]})
        sig_html = f"<h2>Son öneriler</h2>{_table(sig)}"

    page = f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="{cfg.report.refresh_seconds}">
<title>EURUSD Sanal P&L</title>
<meta name="claude:search" content="EURUSD algoritmik işlem modelinin sanal hesap P&L panosu. Son AL/SAT önerisini giriş, stop loss ve take profit ile, günlük pip hedefine ilerlemeyi, kümülatif ve günlük kâr-zararı ve işlem listesini gösterir. Trading dashboard, paper trading.">
<style>{CSS}</style></head><body><div class="wrap">
<h1>EURUSD algo · sanal hesap P&L</h1>
<div class="mut">Veri zamanı: {_local(s['as_of'], tz)} ({html.escape(tz)}) · Son mid: {_fmt(last_mid, 5)} ·
İşlem büyüklüğü {s['trade_size_eur']:,.0f} EUR (1 pip ≈ {s['trade_size_eur'] * 1e-4:,.0f} USD)</div>
<div class="banner">SANAL HESAP: gerçek para, emir ya da broker bağlantısı yok. Öneriler bilgi amaçlıdır. {html.escape(title_note)}</div>
{_rec_card(extra.get("recommendation"), tz)}
<h2>Bugün</h2>
<div class="grid">
 <div class="card" style="grid-column:span 2"><div class="k">Günlük hedef: {today_tot:+.1f} / {tgt:.0f} pip
 (gerçekleşen {s['today_pips']:+.1f}, açık {s['open_pips']:+.1f}; zarar durdurma −{s['daily_stop_pips']:.0f} pip)</div>
 <div class="bar" style="margin-top:10px;height:12px"><i style="width:{tgt_pct:.1f}%"></i></div></div>
 <div class="card" style="grid-column:span 2"><div class="k">Açık pozisyon (limit {s['max_position_eur']:,.0f} EUR)</div>
 <div class="v" style="font-size:14px">{html.escape(pos_txt)}</div></div>
 {_depth_card(extra.get("depth"))}
</div>
<h2>Özet</h2>
<div class="grid">{cards_html}</div>
<h2>Kümülatif P&L (USD)</h2><div class="card">{_line_svg(pnl_curve)}</div>
<h2>Günlük pip (hedef çizgisi {tgt:.0f})</h2><div class="card">{_bars_svg(daily, col="pips", unit="pip", target=tgt)}</div>
<h2>Günlük gerçekleşen P&L (USD)</h2><div class="card">{_bars_svg(daily)}</div>
{sig_html}
{_model_section(model_report)}
<h2>Son {cfg.report.last_trades} işlem</h2>{_table(last_tr)}
<h2>Günlük özet</h2>{_table(daily.iloc[::-1])}
</div></body></html>"""
    p = out / cfg.report.html_name
    p.write_text(page, encoding="utf-8")
    return p
