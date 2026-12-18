"""Temel kontroller: python -m pytest tests  (ya da python tests/test_core.py)"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from algo.config import Config  # noqa: E402
from algo.data.loader import normalize, _rename  # noqa: E402
from algo.model.qcog import QCogModel  # noqa: E402
from algo.trading import PaperEngine  # noqa: E402


def test_fast_path_matches_matrix_math():
    rng = np.random.default_rng(0)
    X = rng.standard_normal((500, 5))
    order = np.argsort(rng.random((500, 5)), 1)
    m = QCogModel(5, seed=1)
    m.params[:2] = [1.0, 0.4]
    assert np.allclose(m.predict_proba(X, order), m.predict_proba_matrix(X, order))


def test_order_matters():
    """A sonra B ≠ B sonra A: Kolmogorov dışı davranışın kendisi."""
    m = QCogModel(5, seed=2)  # model herhangi K ile çalışır
    m.params[:2] = [1.0, 0.4]
    X = np.ones((1, 5))
    ab = m.predict_proba(X, np.array([[0, 1, 2, 3, 4]]))
    ba = m.predict_proba(X, np.array([[1, 0, 2, 3, 4]]))
    assert abs(ab[0] - ba[0]) > 1e-6


def test_turkish_excel_csv(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("Tarih;Saat;Bid;Ask\n15.10.2025;13:45:07;1,16012;1,16020\n")
    from algo.data.loader import read_file
    df = normalize(read_file(str(p)), Config().data)
    assert len(df) == 1 and abs(df["bid"].iloc[0] - 1.16012) < 1e-12


def test_position_limit_respected():
    cfg = Config()
    cfg.strategy.entry_edge = 0.0
    cfg.strategy.cooldown_min = 0
    eng = PaperEngine(cfg)
    ts = pd.date_range("2025-01-07 08:00", periods=300, freq="min", tz="UTC")
    for i, t in enumerate(ts):
        mid = 1.10 + 0.0001 * np.sin(i / 10)
        eng.step(t, mid - 0.00005, mid + 0.00005, mid, 0.9)
    eq = eng.ledger.equity_df()
    assert eq["position_eur"].abs().max() <= cfg.risk.max_position_eur
    assert eq["position_eur"].abs().max() == cfg.risk.trade_size_eur
    assert all(v.volume_usd <= cfg.risk.daily_volume_limit_usd for v in eng.ledger.days.values())


def _trend(eng, start, n, step_pips, p_up, sigma=1.0):
    ts = pd.date_range(start, periods=n, freq="min", tz="UTC")
    for i, t in enumerate(ts):
        mid = 1.10 + step_pips * 1e-4 * i
        eng.step(t, mid - 0.00004, mid + 0.00004, mid, p_up, sigma)
    return eng


def test_recommendation_has_sl_tp_and_take_profit_hits():
    cfg = Config()
    eng = PaperEngine(cfg)
    _trend(eng, "2025-01-07 08:00", 1, 0.0, 0.8)
    rec = eng.recommendation
    assert rec.action == "AL" and rec.stop_loss < rec.entry < rec.take_profit
    assert rec.tp_pips >= rec.sl_pips * cfg.strategy.min_reward_risk - 1e-9
    _trend(eng, "2025-01-07 08:01", 120, 0.5, 0.8)   # dakikada +0.5 pip yükseliş
    tr = eng.ledger.trades_df()
    assert tr["exit_reason"].iloc[0] == "kâr al" and tr["pips"].iloc[0] > 0
    assert tr["minutes"].iloc[0] <= cfg.strategy.max_hold_min


def test_stop_loss_and_daily_stop():
    cfg = Config()
    cfg.strategy.cooldown_min = 0
    eng = _trend(PaperEngine(cfg), "2025-01-07 08:00", 400, -0.5, 0.8)   # sürekli düşüşte AL sinyali
    tr = eng.ledger.trades_df()
    assert set(tr["exit_reason"]) <= {"stop", "günlük zarar durdurma"}
    assert tr["pips"].sum() >= -(cfg.strategy.daily_stop_pips + cfg.strategy.sl_max_pips + 1)
    assert eng.recommendation.action == "BEKLE" and "zarar" in eng.recommendation.reason


def test_daily_target_stops_new_entries():
    cfg = Config()
    cfg.strategy.daily_target_pips = 20
    cfg.strategy.cooldown_min = 0
    eng = _trend(PaperEngine(cfg), "2025-01-07 08:00", 300, 0.5, 0.8)
    d = eng.ledger.daily_df()
    assert d["pips"].iloc[0] >= 20
    assert eng.ledger.open_trade is None and "hedef" in eng.recommendation.reason


def _fake_tile(bid_h, ask_h, w=1600, h=460):
    """GS tile'ına benzeyen yapay görüntü: 8 bid + 8 ask mavi çubuk."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (235, 235, 232))
    d = ImageDraw.Draw(im)
    y0, y1 = int(0.27 * h), int(0.70 * h)
    cw = 76
    for i, v in enumerate(bid_h[::-1]):           # dış → iç
        x = 4 + i * (cw + 2)
        d.rectangle([x, y1 - int(v * (y1 - y0)), x + cw, y1], fill=(46, 92, 165))
    for i, v in enumerate(ask_h):
        x = 980 + i * (cw + 2)
        d.rectangle([x, y1 - int(v * (y1 - y0)), x + cw, y1], fill=(46, 92, 165))
    return im


def test_depth_reader_bars():
    from algo.depth.reader import DepthLayout, calibrate, read_depth
    bid = [0.2, 0.2, 0.3, 0.1, 0.1, 0.7, 0.1, 0.1]
    ask = [0.1, 0.3, 0.8, 0.4, 0.6, 0.2, 0.1, 0.9]
    img = _fake_tile(bid, ask)
    lay = calibrate(img, DepthLayout())
    assert len(lay.bid_cols) == 8 and len(lay.ask_cols) == 8
    snap = read_depth(img, lay, use_ocr=False)
    assert np.allclose(snap.bid, bid, atol=0.02) and np.allclose(snap.ask, ask, atol=0.02)
    assert snap.imbalance(3) < 0                     # ilk 3 seviyede ask ağır
    # bir seviye boşalsa da kolonlar kalibrasyondan bilindiği için yeri kaymaz
    bid2 = bid.copy(); bid2[1] = 0.0
    snap2 = read_depth(_fake_tile(bid2, ask), lay, use_ocr=False)
    assert snap2.bid[1] < 0.02 and abs(snap2.bid[2] - 0.3) < 0.02


def test_bloomberg_workbook_sheets(tmp_path):
    """Şablondaki gibi ayrı Bid_1dk / Ask_1dk sayfaları birleştirilir."""
    from algo.data.loader import read_file
    idx = pd.date_range("2025-06-02 00:01", periods=50, freq="min")
    p = tmp_path / "EURUSD_20250602.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame({"Date": idx, "Close": 1.14}).to_excel(w, sheet_name="Bid_1dk", index=False)
        pd.DataFrame({"Date": idx, "Close": 1.14008}).to_excel(w, sheet_name="Ask_1dk", index=False)
        pd.DataFrame({"Bilgi": ["x"]}).to_excel(w, sheet_name="Talimat", index=False)
    df = normalize(read_file(str(p)), Config().data)
    assert len(df) == 50 and abs((df["ask"] - df["bid"]).iloc[0] - 0.00008) < 1e-12


def test_precedence_and_order_aware_baseline():
    from algo.features import precedence
    from algo.model.baseline import OrderAwareLogistic
    order = np.array([[0, 1, 2], [2, 1, 0]])
    assert precedence(order).tolist() == [[1, 1, 1], [-1, -1, -1]]
    # sonuç sadece sıraya bağlı olsun: düz lojistik göremez, sıralı lojistik görür
    rng = np.random.default_rng(0)
    X = rng.standard_normal((4000, 3))
    o = np.argsort(rng.random((4000, 3)), 1)
    y = (precedence(o)[:, 0] > 0).astype(float)
    from algo.model.baseline import LogisticBaseline
    acc_plain = ((LogisticBaseline().fit(X, y).predict_proba(X) > 0.5) == y).mean()
    acc_order = ((OrderAwareLogistic().fit(X, y, o).predict_proba(X, o) > 0.5) == y).mean()
    assert acc_order > 0.95 and acc_plain < 0.6


def test_fetch_merge_keeps_old_rows(tmp_path):
    from algo.bloomberg import _last_saved, _merge_write
    idx1 = pd.date_range("2025-01-06 00:01", periods=3, freq="min")
    idx2 = pd.date_range("2025-01-06 00:03", periods=3, freq="min")
    p = tmp_path / "EURUSD_bbg_20250106.csv"
    _merge_write(p, pd.DataFrame({"bid": [1.0, 1.0, 1.0], "ask": [1.1, 1.1, 1.1]}, index=idx1))
    n = _merge_write(p, pd.DataFrame({"bid": [2.0, 2.0, 2.0], "ask": [2.1, 2.1, 2.1]}, index=idx2))
    assert n == 5
    assert str(_last_saved(tmp_path)) == "2025-01-06 00:05:00"

def test_intrabar_stop_and_take_profit():
    """Canlıda stop/kâr al dakika sonunu beklemeden, ilk değen kotasyonda kapanır."""
    cfg = Config()
    eng = PaperEngine(cfg)
    _trend(eng, "2025-01-07 08:00", 1, 0.0, 0.8)
    _trend(eng, "2025-01-07 08:01", 1, 0.0, 0.8)
    t = eng.ledger.open_trade
    assert t is not None and t.side == "LONG"
    ts = pd.Timestamp("2025-01-07 08:01:30", tz="UTC")
    assert eng.check_stops(ts, t.entry_px + 1e-5, t.entry_px + 9e-5) is None      # arada: açık kalır
    assert eng.check_stops(ts, t.tp_px + 1e-5, t.tp_px + 9e-5) == "kâr al"
    assert eng.ledger.open_trade is None and eng.ledger.trades_df()["pips"].iloc[0] > 0


def test_training_validation_restarts_and_balance():
    from algo.config import ModelConfig
    from algo.model.trainer import balanced_log_loss, fit_qcog, log_loss
    y = np.array([1.0, 0, 0, 0])
    p = np.full(4, 0.25)
    assert balanced_log_loss(y, p) > log_loss(y, p)        # azınlık sınıfı eşit ağırlık alır
    rng = np.random.default_rng(0)
    n = 3000
    df = pd.DataFrame({"y": (rng.random(n) < 0.5).astype(float)})
    from algo.features import FEATURES
    for f in FEATURES:
        df[f] = rng.normal(size=n)
        df["age_" + f] = rng.integers(0, 100, n)
    cfg = ModelConfig(epochs=30, restarts=2, min_epochs=10, eval_every=10, patience=20, batch_size=500)
    m = fit_qcog(df, cfg, log=lambda *_: None)
    assert m.fit_info["baslangic"] == 2 and m.fit_info["dogrulama_bar"] == 600
    assert m.fit_info["en_iyi_epoch"] >= 10



def test_sparse_quotes_still_close_bars(tmp_path):
    """Fiyat seyrek gelse de (ya da hiç değişmese de) kalp atışıyla her dakika bar kapanır."""
    from algo.bloomberg import _num, complete_quote
    from algo.live import LiveRunner
    assert _num("1,07165") == 1.07165 and _num("#N/A Requesting Data...") is None
    q = complete_quote({"last": 1.0716})                 # yalnız PX_LAST
    assert abs(q["ask"] - q["bid"] - 1e-4) < 1e-12
    assert complete_quote({"bid": 1.0716, "ask": 1.0717})["bid"] == 1.0716
    cfg = Config()
    cfg.report.out_dir = str(tmp_path / "out")
    cfg.live.live_dir = str(tmp_path / "live")
    r = LiveRunner(cfg, QCogModel(), None, persist=False, session_dir=str(tmp_path / "canli"), fresh=True, log=lambda *_: None)
    t0 = pd.Timestamp("2025-01-07 08:00:05", tz="UTC")
    r.on_quote(t0, {"bid": 1.0716, "ask": 1.0717})
    for k in range(1, 6 * 60):                         # 6 dk boyunca yalnız kalp atışı
        r.on_quote(t0 + pd.Timedelta(seconds=k), None)
    assert len(r.live_ticks) == 6 and len(r.chart) == 6     # 08:00-08:05 dakikaları
    assert len(list((tmp_path / "canli" / "ekran").glob("durum_*.json"))) == 1
    r.on_quote(t0 + pd.Timedelta(minutes=40), None)    # piyasa kapalı: bayat fiyatla bar üretme
    assert len(r.live_ticks) == 6


def test_locked_status_file_does_not_stop_trading(tmp_path):
    """Windows'ta yer değiştirme reddedilse de (kilitli dosya) ekran güncellenmeli, program durmamalı."""
    from algo.live import LiveRunner
    cfg = Config()
    cfg.report.out_dir = str(tmp_path / "out")
    cfg.live.live_dir = str(tmp_path / "live")
    msgs = []
    r = LiveRunner(cfg, QCogModel(), None, persist=False, session_dir=str(tmp_path / "canli"), fresh=True, log=msgs.append)
    orig = Path.replace

    def kilitli(self, target):
        raise PermissionError(5, "Access is denied")
    Path.replace = kilitli
    try:
        t0 = pd.Timestamp("2025-01-07 08:00:05", tz="UTC")
        for k in range(130):
            r.on_quote(t0 + pd.Timedelta(seconds=k), {"bid": 1.0716, "ask": 1.0717})
    finally:
        Path.replace = orig
    assert len(r.live_ticks) == 2
    f = sorted((tmp_path / "canli" / "ekran").glob("durum_*.json"))[-1]
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["bid"] == 1.0716

if __name__ == "__main__":
    import tempfile
    test_fast_path_matches_matrix_math()
    test_order_matters()
    with tempfile.TemporaryDirectory() as d:
        test_turkish_excel_csv(Path(d))
    test_position_limit_respected()
    test_recommendation_has_sl_tp_and_take_profit_hits()
    test_stop_loss_and_daily_stop()
    test_daily_target_stops_new_entries()
    test_depth_reader_bars()
    with tempfile.TemporaryDirectory() as d:
        test_bloomberg_workbook_sheets(Path(d))
    test_precedence_and_order_aware_baseline()
    with tempfile.TemporaryDirectory() as d:
        test_fetch_merge_keeps_old_rows(Path(d))
    test_intrabar_stop_and_take_profit()
    test_training_validation_restarts_and_balance()
    with tempfile.TemporaryDirectory() as d:
        test_sparse_quotes_still_close_bars(Path(d))
    with tempfile.TemporaryDirectory() as d:
        test_locked_status_file_does_not_stop_trading(Path(d))
    print("tüm testler geçti")
