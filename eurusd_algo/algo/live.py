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
import time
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
                 persist: bool = True, log=print, session_dir: str | None = None, fresh: bool = False,
                 source_name: str = ""):
        """session_dir verilirse canlı oturum o klasörde tutulur (ekran/durum_*.json panel ekranını besler).
        fresh=True: sanal hesap sıfırdan başlar (P&L 0), eski oturum arşivlenir."""
        self.cfg, self.model, self.log, self.note, self.persist = cfg, model, log, note, persist
        self.out = Path(cfg.report.out_dir)
        self.live_dir = Path(cfg.live.live_dir)
        self.live_dir.mkdir(parents=True, exist_ok=True)
        self.session = Path(session_dir) if session_dir else None
        self.source_name = source_name
        if self.session:
            self.session.mkdir(parents=True, exist_ok=True)
            self.state_path = self.session / "state.pkl"
            if fresh:
                self._archive_session()
        else:
            self.state_path = self.out / "live_state.pkl"
        self.fresh = fresh
        self.engine = self._load_engine()
        self.history = history if history is not None else pd.DataFrame(columns=["bid", "ask"], dtype=float)
        self.buf: list[tuple] = []        # bu dakikanın kotasyonları
        self.cur_minute = None
        self.live_ticks: list[pd.DataFrame] = []
        self.started = pd.Timestamp.now(tz="UTC")
        self.first_ts = None
        self.last_quote: tuple | None = None
        self.last_p_up = float("nan")
        self._last_write = 0.0
        self.max_stale_min = 15          # bu kadar dakika fiyat gelmezse (piyasa kapalı) bar üretme
        self.chart = self._history_chart()   # son 24 saatin 1 dk mid mumları: [ts, o, h, l, c]

    # ------------------------------------------------------------ oturum (panel ekranı)
    def _archive_session(self) -> None:
        files = [self.session / f for f in ("durum.json", "state.pkl", "islemler.csv")]
        files += sorted((self.session / "ekran").glob("durum_*.json"))[-1:]
        if not any(f.exists() for f in files):
            return
        arc = self.session / "arsiv" / pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
        arc.mkdir(parents=True, exist_ok=True)
        for f in files:
            if f.exists():
                try:
                    f.replace(arc / f.name)
                except OSError:     # Windows'ta kilitli dosya: kopyala, kalanı yeni oturumu etkilemez
                    try:
                        (arc / f.name).write_bytes(f.read_bytes())
                        f.unlink()
                    except OSError:
                        pass
        self._clean_screens(keep=None)

    def _clean_screens(self, keep) -> None:
        for f in (self.session / "ekran").glob("durum_*.json"):
            if f != keep:
                try:
                    f.unlink()
                except OSError:
                    pass

    def _history_chart(self) -> list:
        h = self.history
        if h is None or h.empty:
            return []
        h = h[h.index >= h.index[-1] - pd.Timedelta(hours=24)]
        mid = ((h["bid"] + h["ask"]) / 2).resample("1min").ohlc().dropna()
        return [[t.isoformat(), *map(float, r)] for t, r in zip(mid.index, mid.to_numpy())]

    def _add_chart_bar(self, df: pd.DataFrame) -> None:
        mid = (df["bid"] + df["ask"]) / 2
        t = df.index[0].floor("min")
        self.chart.append([t.isoformat(), float(mid.iloc[0]), float(mid.max()), float(mid.min()), float(mid.iloc[-1])])
        cutoff = (t - pd.Timedelta(hours=24)).isoformat()
        while self.chart and self.chart[0][0] < cutoff:
            self.chart.pop(0)

    def _session_stats(self, mid: float) -> dict:
        L = self.engine.ledger
        tr = L.trades
        pnl = [t.pnl_usd for t in tr]
        pips = [t.pips for t in tr]
        wins = [x for x in pnl if x > 0]
        losses = [x for x in pnl if x <= 0]
        realized = float(sum(pnl))
        unreal = float(L.unrealized_usd(mid)) if mid == mid else 0.0
        eq = [(t.isoformat(), float(e - L.start_cash)) for t, e, *_ in L.equity]
        step = max(1, len(eq) // 600)
        peak, mdd = 0.0, 0.0
        for _, e in eq:
            peak = max(peak, e)
            mdd = min(mdd, e - peak)
        return {
            "toplam_usd": realized + unreal, "gerceklesen_usd": realized, "acik_usd": unreal,
            "islem": len(tr), "kazanan": len(wins), "kaybeden": len(losses),
            "kazanma_orani": len(wins) / len(tr) if tr else None,
            "islem_basi_usd": realized / len(tr) if tr else None,
            "islem_basi_pip": sum(pips) / len(tr) if tr else None,
            "toplam_pip": float(sum(pips)) + (float(L.unrealized_pips(mid)) if mid == mid else 0.0),
            "ort_kazanc_usd": sum(wins) / len(wins) if wins else None,
            "ort_kayip_usd": sum(losses) / len(losses) if losses else None,
            "kar_faktoru": (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None,
            "en_iyi_usd": max(pnl) if pnl else None, "en_kotu_usd": min(pnl) if pnl else None,
            "komisyon_usd": float(sum(t.fees_usd for t in tr)),
            "ort_sure_dk": sum(t.minutes for t in tr) / len(tr) if tr else None,
            "maks_dusus_usd": mdd,
            "egri": eq[::step] + ([eq[-1]] if eq and (len(eq) - 1) % step else []),
        }

    def _write_status(self, force: bool = False) -> None:
        if not self.session or self.last_quote is None:
            return
        now = time.time()
        if not force and now - self._last_write < 2.0:
            return
        self._last_write = now
        ts, bid, ask = self.last_quote
        mid = (bid + ask) / 2
        L = self.engine.ledger
        t = L.open_trade
        rec = self.engine.recommendation
        chart = list(self.chart)
        if self.buf:   # bu dakikanın henüz kapanmamış mumu
            mids = [(d["bid"] + d["ask"]) / 2 for _, d in self.buf if "bid" in d and "ask" in d]
            if mids:
                chart.append([self.buf[0][0].floor("min").isoformat(), mids[0], max(mids), min(mids), mids[-1]])
        durum = {
            "guncelleme": pd.Timestamp.now(tz="UTC").isoformat(),
            "kaynak": self.source_name, "not": self.note,
            "oturum_baslangic": self.started.isoformat(),
            "ilk_kotasyon": self.first_ts.isoformat() if self.first_ts is not None else None,
            "son_kotasyon": ts.isoformat(), "bid": bid, "ask": ask, "mid": mid,
            "spread_pip": (ask - bid) / self.cfg.data.pip,
            "p_yukari": None if self.last_p_up != self.last_p_up else self.last_p_up,
            "pozisyon": None if t is None else {
                "yon": t.side, "miktar_eur": t.qty_eur, "giris_zaman": t.entry_ts.isoformat(), "giris": t.entry_px,
                "stop": None if t.sl_px != t.sl_px else t.sl_px, "kar_al": None if t.tp_px != t.tp_px else t.tp_px,
                "pip": float(L.unrealized_pips(mid)), "usd": float(L.unrealized_usd(mid)),
                "sure_dk": (ts - t.entry_ts).total_seconds() / 60},
            "oneri": rec.to_dict() if rec else None,
            "ozet": self._session_stats(mid),
            "islemler": [{"yon": x.side, "miktar_eur": x.qty_eur, "giris_zaman": x.entry_ts.isoformat(),
                          "giris": x.entry_px, "cikis_zaman": x.exit_ts.isoformat(), "cikis": x.exit_px,
                          "stop": None if x.sl_px != x.sl_px else x.sl_px,
                          "kar_al": None if x.tp_px != x.tp_px else x.tp_px,
                          "pip": x.pips, "usd": x.pnl_usd, "sure_dk": x.minutes, "neden": x.exit_reason}
                         for x in L.trades],
            "grafik": chart,
        }
        # panel yarım dosya okumasın: önce .tmp, sonra yer değiştir. Windows'ta panel (ya da
        # antivirüs) dosyayı o an okuyorsa yer değiştirme reddedilir: kısa bekleyip tekrar dene,
        # olmazsa bu yazımı atla (2 sn sonra yenisi yazılır). Ekran dosyası trade'i asla durdurmaz.
        # Her yazım YENİ bir dosya (ekran/durum_<oturum>_<sıra>.json); panel en yenisini okur.
        # Windows'ta (Masaüstü/OneDrive, antivirüs, panelin o anki okuması) aynı dosyanın üzerine
        # yazmak ya da yer değiştirmek reddedilebiliyor; yeni ad bu kilitlerin hiçbirine takılmaz.
        # Eski dosyalar silinmeye çalışılır, silinemeyen kalsa da daha yeni ad onu geçer.
        self._seq = getattr(self, "_seq", 0) + 1
        d = self.session / "ekran"
        d.mkdir(exist_ok=True)
        path = d / f"durum_{self.started:%Y%m%d%H%M%S}_{self._seq:09d}.json"
        if self._safe_write(path, json.dumps(durum, ensure_ascii=False, default=str).encode("utf-8")):
            self._clean_screens(keep=path)

    def _safe_write(self, path: Path, data: bytes) -> bool:
        """Önce .tmp + yer değiştirme (yarım dosya olmasın). Windows'ta hedef dosya açıksa ya da
        OneDrive/antivirüs tutuyorsa yer değiştirme reddedilir; o zaman dosyanın içine doğrudan
        yazılır (panel yarım okursa son iyi durumu gösterir)."""
        tmp = path.with_name(path.name + ".tmp")
        err = None
        if not getattr(self, "_no_replace", False):
            for i in range(3):
                try:
                    tmp.write_bytes(data)
                    tmp.replace(path)
                    self._replace_fail = 0
                    return True
                except OSError as e:          # PermissionError [WinError 5/32]
                    err = e
                    time.sleep(0.05 * (i + 1))
            self._replace_fail = getattr(self, "_replace_fail", 0) + 1
            if self._replace_fail >= 5:       # sürekli reddediliyorsa bundan sonra doğrudan yaz
                self._no_replace = True
        for i in range(5):
            try:
                with open(path, "r+b" if path.exists() else "wb") as f:
                    f.write(data)
                    f.truncate()
                return True
            except OSError as e:
                err = e
                time.sleep(0.05 * (i + 1))
        self._write_fail = getattr(self, "_write_fail", 0) + 1
        if self._write_fail in (1, 10) or self._write_fail % 500 == 0:
            self.log(f"[uyarı] {path.name} yazılamadı ({self._write_fail}. kez), devam ediliyor: {err}")
        return False

    def _load_engine(self) -> PaperEngine:
        if (self.persist or self.session) and not self.fresh and self.state_path.exists():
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

    def _clock(self, ts: pd.Timestamp) -> None:
        """Dakika değiştiyse barı kapat. O dakikada hiç yeni fiyat gelmediyse son kotasyonla
        (fiyat sabit) bar üretilir; böylece seyrek kotasyonda da model her dakika çalışır."""
        minute = ts.floor("min")
        if self.cur_minute is None:
            self.cur_minute = minute
            return
        if minute <= self.cur_minute:
            return
        if not self.buf and self.last_quote is not None and (ts - self.last_quote[0]) <= pd.Timedelta(minutes=self.max_stale_min):
            lt, bid, ask = self.last_quote
            self.buf.append((self.cur_minute + pd.Timedelta(seconds=59), {"bid": bid, "ask": ask}))
        if self.buf:
            self._close_bar()
        self.cur_minute = minute

    def on_quote(self, ts: pd.Timestamp, q: dict | None) -> None:
        """q=None: kaynaktan kalp atışı (yeni fiyat yok); yalnızca saat ilerler."""
        self._clock(ts)
        if q is None:
            if self.session and self.last_quote is not None:
                self._write_status()
            return
        self.buf.append((ts, {k: q[k] for k in TICK_COLS if k in q and q[k] is not None}))
        if self.persist:
            self._save_tick(ts, q)
        try:
            bid, ask = float(q["bid"]), float(q["ask"])
        except (KeyError, TypeError, ValueError):
            return
        if not (ask > bid > 0):
            return
        if self.first_ts is None:
            self.first_ts = ts
        self.last_quote = (ts, bid, ask)
        # stop / kâr al: dakika kapanışını beklemeden, her kotasyonda
        why = self.engine.check_stops(ts, bid, ask)
        if why:
            t = self.engine.ledger.trades[-1]
            self.log(f"{ts:%H:%M:%S} UTC  KAPANDI ({why})  {t.side}  {t.pips:+.1f} pip  {t.pnl_usd:+,.0f} USD")
            if self.persist or self.session:
                self._safe_write(self.state_path, pickle.dumps(self.engine))
            self._write_status(force=True)
        else:
            self._write_status()

    def _close_bar(self) -> None:
        idx = pd.DatetimeIndex([t for t, _ in self.buf])
        df = pd.DataFrame([d for _, d in self.buf], index=idx).apply(pd.to_numeric, errors="coerce")
        df = df[(df["ask"] > df["bid"]) & (df["bid"] > 0)]
        self.buf = []
        if df.empty:
            return
        self.live_ticks.append(df)
        self._add_chart_bar(df)
        cfg = self.cfg
        parts = [x for x in (self.history, *self.live_ticks) if x is not None and len(x)]
        ticks = pd.concat(parts).sort_index()
        ticks[["bid", "ask"]] = ticks[["bid", "ask"]].astype(float)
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
        n_before = len(self.engine.ledger.trades)
        had_pos = self.engine.ledger.open_trade is not None
        self.engine.step(ts, last["bid"], last["ask"], last["mid"], p_up, last.get("sigma_pips", float("nan")))
        self.last_p_up = p_up
        L = self.engine.ledger
        if len(L.trades) > n_before:
            t = L.trades[-1]
            self.log(f"{ts:%H:%M} UTC  KAPANDI ({t.exit_reason})  {t.side}  {t.pips:+.1f} pip  {t.pnl_usd:+,.0f} USD")
        if L.open_trade is not None and (not had_pos or len(L.trades) > n_before):
            t = L.open_trade
            self.log(f"{ts:%H:%M} UTC  AÇILDI  {t.side} {t.qty_eur:,.0f} EUR @ {t.entry_px:.5f}  "
                     f"stop {t.sl_px:.5f}  kâr al {t.tp_px:.5f}")
        self._publish(ts, last["mid"], p_up)
        self._write_status(force=True)

    def _publish(self, ts, mid, p_up) -> None:
        rec = self.engine.recommendation
        depth = depth_latest(self.cfg.data.depth_dir, self.cfg.depth.max_age_sec)
        extra = {"recommendation": rec.to_dict() if rec else None, "signals": self.engine.signals[-30:],
                 "depth": depth}
        write_report(self.engine.ledger, self.cfg, ts, mid, None, self.note, extra)
        (self.out / "oneri.json").write_text(json.dumps(extra["recommendation"], indent=2, ensure_ascii=False))
        if self.persist or self.session:
            self._safe_write(self.state_path, pickle.dumps(self.engine))
        if rec and rec.action in ("AL", "SAT") and self.engine.ledger.open_trade is None:
            self.log(f"{ts:%H:%M} UTC  öneri {rec.action} (pozisyon açılmadı)  giriş {rec.entry:.5f}  stop {rec.stop_loss:.5f} "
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
