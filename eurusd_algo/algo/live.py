"""Canlı sanal trade: Bloomberg kotasyonu → 1 dk bar → model → öneri (AL/SAT, stop, kâr al) → sanal hesap → dashboard.

Her dakika kapanışında:
  - son `history_days` günün barları + bugün gelen kotasyonlardan özellikler yeniden hesaplanır,
  - (varsa) ekrandan okunan GS derinlik dengesizliği eklenir,
  - model P(yukarı) verir, strateji öneri üretir, sanal broker uygular,
  - outputs/pnl.html, outputs/oneri.json güncellenir, hesap durumu outputs/live_state.pkl'ye kaydedilir
    (program kapanıp açılırsa kaldığı yerden devam eder).
Gelen her kotasyon data/live/ticks_YYYYMMDD.csv'ye de yazılır; bu dosyalar sonra eğitim verisi olur.
"""
from __future__ import annotations

import csv
import json
import pickle
from pathlib import Path

import pandas as pd

from .config import Config
from .data import add_sigma, attach_depth, data_files, load_ticks, to_bars
from .depth.capture import latest as depth_latest
from .depth.capture import load_depth
from .features import build_features, model_inputs
from .model import QCogModel
from .reporting import write_report
from .trading import PaperEngine

TICK_COLS = ["bid", "ask", "last", "bid_size", "ask_size", "dxy", "us2y", "de2y", "vol1m"]


class LiveRunner:
    def __init__(self, cfg: Config, model: QCogModel, history: pd.DataFrame | None, note: str = "",
                 persist: bool = True, log=print):
        self.cfg, self.model, self.log, self.note, self.persist = cfg, model, log, note, persist
        self.out = Path(cfg.report.out_dir)
        self.live_dir = Path(cfg.live.live_dir)
        self.live_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.out / "live_state.pkl"
        self.engine = self._load_engine()
        self.history = history if history is not None else pd.DataFrame(columns=["bid", "ask"])
        self.buf: list[tuple] = []        # bu dakikanın kotasyonları
        self.cur_minute = None
        self.live_ticks: list[pd.DataFrame] = []

    def _load_engine(self) -> PaperEngine:
        if self.persist and self.state_path.exists():
            try:
                eng = pickle.loads(self.state_path.read_bytes())
                eng.cfg = self.cfg
                self.log(f"Sanal hesap durumu yüklendi ({len(eng.ledger.trades)} işlem)")
                return eng
            except Exception as e:
                self.log(f"[uyarı] durum okunamadı, sıfırdan başlıyor: {e}")
        return PaperEngine(self.cfg)

    def _save_tick(self, ts: pd.Timestamp, q: dict) -> None:
        p = self.live_dir / f"ticks_{ts:%Y%m%d}.csv"
        new = not p.exists()
        with p.open("a", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["timestamp_utc", *TICK_COLS])
            w.writerow([ts.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], *[q.get(c, "") for c in TICK_COLS]])

    def on_quote(self, ts: pd.Timestamp, q: dict) -> None:
        minute = ts.floor("min")
        if self.cur_minute is not None and minute > self.cur_minute and self.buf:
            self._close_bar()
        self.cur_minute = minute
        self.buf.append((ts, {k: q[k] for k in TICK_COLS if k in q and q[k] is not None}))
        if self.persist:
            self._save_tick(ts, q)

    def _close_bar(self) -> None:
        idx = pd.DatetimeIndex([t for t, _ in self.buf])
        df = pd.DataFrame([d for _, d in self.buf], index=idx).apply(pd.to_numeric, errors="coerce")
        df = df[(df["ask"] > df["bid"]) & (df["bid"] > 0)]
        self.buf = []
        if df.empty:
            return
        self.live_ticks.append(df)
        cfg = self.cfg
        ticks = pd.concat([self.history, *self.live_ticks]).sort_index()
        start = ticks.index[-1] - pd.Timedelta(days=cfg.live.history_days)
        ticks = ticks[ticks.index >= start]
        bars = to_bars(ticks, cfg.data)
        bars = attach_depth(bars, load_depth(cfg.data.depth_dir, start), cfg.data.bar_seconds)
        bars = add_sigma(bars, cfg.strategy.vol_window, cfg.data.pip)
        f = build_features(bars, cfg.features)
        X, order = model_inputs(f.iloc[-1:])
        p_up = float(self.model.predict_proba(X, order)[0]) if f["mom"].notna().iloc[-1] else float("nan")
        last = bars.iloc[-1]
        ts = bars.index[-1]
        self.engine.step(ts, last["bid"], last["ask"], last["mid"], p_up, last.get("sigma_pips", float("nan")))
        self._publish(ts, last["mid"], p_up)

    def _publish(self, ts, mid, p_up) -> None:
        rec = self.engine.recommendation
        depth = depth_latest(self.cfg.data.depth_dir, self.cfg.depth.max_age_sec)
        extra = {"recommendation": rec.to_dict() if rec else None, "signals": self.engine.signals[-30:],
                 "depth": depth}
        write_report(self.engine.ledger, self.cfg, ts, mid, None, self.note, extra)
        (self.out / "oneri.json").write_text(json.dumps(extra["recommendation"], indent=2, ensure_ascii=False))
        if self.persist:
            self.state_path.write_bytes(pickle.dumps(self.engine))
        if rec and rec.action in ("AL", "SAT"):
            self.log(f"{ts:%H:%M} UTC  {rec.action}  giriş {rec.entry:.5f}  stop {rec.stop_loss:.5f} "
                     f"({rec.sl_pips:.0f} pip)  kâr al {rec.take_profit:.5f} ({rec.tp_pips:.0f} pip)  P(yukarı) {p_up:.3f}")

    def run(self, source) -> PaperEngine:
        for ts, q in source:
            self.on_quote(ts, q)
        if self.buf:
            self._close_bar()
        return self.engine


def load_history(cfg: Config, log=print) -> pd.DataFrame | None:
    """Canlı başlangıç için son günlerin verisi: data/raw + data/live."""
    paths = (data_files(cfg.data.raw_dir, cfg.data.file_glob)[-2:]          # haftalık dosyalar
             + data_files(cfg.live.live_dir, "ticks_*.csv")[-cfg.live.history_days:])  # günlük canlı kayıtlar
    if not paths:
        log("[uyarı] geçmiş veri yok; özellikler ~4 saat canlı veriden sonra oluşur")
        return None
    t = load_ticks(cfg.data, paths)
    return t[t.index >= t.index[-1] - pd.Timedelta(days=cfg.live.history_days)]
