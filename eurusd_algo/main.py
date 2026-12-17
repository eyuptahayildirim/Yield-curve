"""Komut satırı giriş noktası (eurusd_algo klasöründen çalıştır).

Veri
  python main.py excel-template            # Bloomberg Excel şablonu → bloomberg/EURUSD_bloomberg_sablon.xlsx
  python main.py fetch --days 120          # blpapi ile 1 dk bid/ask geçmişi → data/raw/ (Terminal açık makinede)
                                           #   artımlı: sadece son kayıttan sonrası çekilir; --full baştan çeker
  python main.py sample --days 40          # gerçek veri yokken sentetik veri (data/sample/)
  python main.py check                     # veriyi oku, özet yazdır

Model ve geriye dönük sanal trade
  python main.py train                     # modeli eğit → outputs/model_params.json
  python main.py paper                     # eğitimde görülmemiş dönemde sanal trade → outputs/pnl.html
  python main.py all                       # train + paper
  python main.py deneme                    # Bloomberg'siz deneme: sentetik veri + train + paper
  python main.py guncelle                  # fetch (sadece eksik kısım) + train + paper

Canlı (sanal para)
  python main.py live --source excel       # açık Excel'deki BDP hücrelerinden (xlwings)
  python main.py live --source blpapi      # Bloomberg API aboneliği
  python main.py live --source replay      # test: son veri dosyasını canlıymış gibi oynatır

GS market depth ekranı (API yok, ekrandan okuma)
  python main.py depth-calibrate --box 100,200,1600,465 [--image ekran.png]
  python main.py depth-capture             # saniyede 4 kare okur → data/depth/

Ayar dosyası: --config ayarlar.json (bkz. algo/config.py)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import pandas as pd

from algo.config import ROOT, load_config
from algo.data import add_sigma, attach_depth, data_files, generate, load_ticks, summarize, to_bars, write_weekly_csv
from algo.depth.capture import load_depth
from algo.features import build_features, model_inputs
from algo.model import QCogModel, train_and_report
from algo.reporting import write_report
from algo.trading import PaperEngine, ReplayFeed

SAMPLE_DIR = ROOT / "data" / "sample"


def data_dir(cfg, override: str | None) -> str:
    if override:
        return override
    if data_files(cfg.data.raw_dir, cfg.data.file_glob):
        return cfg.data.raw_dir
    print(f"[uyarı] {cfg.data.raw_dir} boş; sentetik veri kullanılıyor ({SAMPLE_DIR})")
    return str(SAMPLE_DIR)


def load_bars(cfg, ddir: str) -> pd.DataFrame:
    """Ham dosyaları barlara çevirir. Her dosya bir kez okunur ve data/store/ içine kaydedilir;
    sonraki çalıştırmalarda sadece yeni ya da değişmiş dosyalar okunur."""
    paths = data_files(ddir, cfg.data.file_glob)
    if not paths:
        sys.exit(f"Veri yok: {ddir}. Önce `python main.py sample` çalıştır ya da dosyaları data/raw/ içine koy.")
    store = ROOT / "data" / "store"
    store.mkdir(parents=True, exist_ok=True)
    cfg_key = hashlib.md5(json.dumps(cfg.data.__dict__, sort_keys=True, default=str).encode()).hexdigest()[:8]
    parts, fresh = [], 0
    for p in paths:
        st = os.stat(p)
        key = hashlib.md5(f"{os.path.abspath(p)}|{st.st_size}|{st.st_mtime_ns}|{cfg_key}".encode()).hexdigest()[:12]
        cache = store / f"{Path(p).stem}_{key}.pkl"
        if cache.exists():
            try:
                parts.append(pd.read_pickle(cache))
                continue
            except Exception:   # farklı pandas/numpy sürümüyle yazılmış depo dosyası: yeniden oku
                pass
        for old in store.glob(f"{Path(p).stem}_*.pkl"):   # aynı dosyanın eski sürümü
            old.unlink()
        b = to_bars(load_ticks(cfg.data, [p]), cfg.data)
        b.to_pickle(cache)
        parts.append(b)
        fresh += 1
    if fresh:
        print(f"{fresh} yeni/değişmiş dosya okundu ve depoya yazıldı, {len(paths) - fresh} dosya depodan geldi.")
    bars = pd.concat(parts).sort_index()
    bars = bars[~bars.index.duplicated(keep="last")]
    bars = attach_depth(bars, load_depth(cfg.data.depth_dir), cfg.data.bar_seconds)
    return add_sigma(bars, cfg.strategy.vol_window, cfg.data.pip)


def cmd_sample(cfg, args):
    df = generate(days=args.days, seed=args.seed)
    paths = write_weekly_csv(df, str(SAMPLE_DIR))
    print(f"{len(df):,} satır, {len(paths)} haftalık CSV → {SAMPLE_DIR}")


def cmd_check(cfg, args):
    ddir = data_dir(cfg, args.data)
    ticks = load_ticks(cfg.data, data_files(ddir, cfg.data.file_glob))
    print(json.dumps(summarize(ticks, cfg.data), indent=2))
    print(ticks.head())


def cmd_train(cfg, args):
    bars = load_bars(cfg, data_dir(cfg, args.data))
    f = build_features(bars, cfg.features)
    model, report = train_and_report(f, cfg.model, cfg.strategy.entry_edge,
                                     qq_lookback=cfg.features.salience_lookback)
    model.save(cfg.model.params_path, meta={"test_period": report["test_period"]})
    Path(cfg.report.out_dir, "model_report.json").write_text(json.dumps(report, indent=2))
    for split in ("train", "test"):
        r = report[split]
        q, l, lo = r["qcog"], r["logistic"], r["logistic_order"]
        print(f"{split:5s}  AUC kuantum {q['auc']:.3f} | lojistik {l['auc']:.3f} | sıralı lojistik {lo['auc']:.3f} "
              f"| yukarı oranı {r['base_rate_up']:.3f}")
    print("Sıra teşhisi:", json.dumps(report["order_diagnostics"], indent=2))
    print("QQ testi:", json.dumps(report["qq_test"]["summary"], ensure_ascii=False))
    for row in report["qq_test"]["pairs"]:
        print(f"  {row['pair']:20s} sıra z {row['order_z']:+6.2f}  q z {row['q_z']:+6.2f}  {row['verdict']}")


def _load_model(cfg) -> QCogModel:
    if not Path(cfg.model.params_path).exists():
        sys.exit("Model yok. Önce `python main.py train`.")
    return QCogModel.load(cfg.model.params_path)


def cmd_paper(cfg, args):
    model = _load_model(cfg)
    ddir = data_dir(cfg, args.data)
    bars = load_bars(cfg, ddir)
    f = build_features(bars, cfg.features)
    meta = json.loads(Path(cfg.model.params_path).read_text()).get("meta", {})
    X, order = model_inputs(f)
    bars = bars.assign(p_up=model.predict_proba(X, order))
    bars = bars[f["mom"].notna().to_numpy()]

    start = args.start or meta.get("test_period", [None])[0]
    if start:
        bars = bars[bars.index >= pd.Timestamp(start)]
        print(f"Sanal trade başlangıcı: {start} (eğitimde görülmemiş dönem)")
    report_path = Path(cfg.report.out_dir, "model_report.json")
    model_report = json.loads(report_path.read_text()) if report_path.exists() else None
    note = "Sentetik veri: sonuçlar gerçek performansı göstermez." if ddir == str(SAMPLE_DIR) else ""

    def extra(engine):
        rec = engine.recommendation
        return {"recommendation": rec.to_dict() if rec else None, "signals": engine.signals[-30:]}

    def progress(engine, last):
        write_report(engine.ledger, cfg, last[0], last[1], model_report, note, extra(engine))

    engine = PaperEngine(cfg)
    every = 1 if args.speed else 1440
    engine.run(ReplayFeed(bars, args.speed), progress, every=every)
    p = write_report(engine.ledger, cfg, bars.index[-1], bars["mid"].iloc[-1], model_report, note, extra(engine))
    # DİBS panelinin EURUSD sayfası için: hangi veriyle, ne zaman çalıştı
    Path(cfg.report.out_dir, "run_info.json").write_text(json.dumps({
        "sentetik": ddir == str(SAMPLE_DIR), "veri": ddir, "baslangic": str(bars.index[0]),
        "bitis": str(bars.index[-1]), "calisma": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")}, ensure_ascii=False))
    tr = engine.ledger.trades_df()
    daily = engine.ledger.daily_df()
    print(f"{len(tr)} işlem, toplam {tr['pips'].sum() if len(tr) else 0:+.1f} pip, "
          f"P&L {tr['pnl_usd'].sum() if len(tr) else 0:+,.0f} USD, "
          f"hedefe ulaşılan gün {int((daily['pips'] >= cfg.strategy.daily_target_pips).sum()) if len(daily) else 0}"
          f"/{len(daily)}, risk reddi: {len(engine.risk.rejections)} → {p}")


def cmd_live(cfg, args):
    from algo.bloomberg import BlpapiLive, CsvReplayLive, ExcelLive
    from algo.live import LiveRunner, load_history

    model = _load_model(cfg)
    src = args.source or cfg.live.source
    history = load_history(cfg)
    if src == "excel":
        source = ExcelLive(args.book or cfg.live.excel_book, cfg.live.excel_sheet, cfg.live.poll_seconds, log=print)
    elif src == "blpapi":
        source = BlpapiLive(cfg.live.ticker, log=print)
    elif src == "replay":   # prova: son dosyanın son günü canlıymış gibi
        paths = data_files(data_dir(cfg, args.data), cfg.data.file_glob)
        ticks = load_ticks(cfg.data, paths[-2:])
        cut = ticks.index[-1] - pd.Timedelta(days=1)
        history, live = ticks[ticks.index < cut], ticks[ticks.index >= cut]
        source = CsvReplayLive(live, args.speed)
        cfg.live.live_dir = str(Path(cfg.report.out_dir) / "replay_live")
    else:
        sys.exit(f"Bilinmeyen kaynak: {src}")
    # canlı oturum ayrı klasörde: geriye dönük test sonuçlarının (outputs/) üzerine yazmaz
    session = Path(cfg.report.out_dir) / "canli"
    cfg.report.out_dir = str(session)
    adlar = {"blpapi": "Bloomberg API", "excel": "Bloomberg Excel", "replay": "Prova (kayıttan, gerçek değil)"}
    print(f"Canlı sanal trade başladı ({adlar.get(src, src)}). "
          f"{'Yeni oturum: P&L sıfırdan. ' if args.yeni_oturum else ''}Ekran: panel > EURUSD canlı  (Ctrl+C ile dur)")
    runner = LiveRunner(cfg, model, history, note=f"Canlı kaynak: {adlar.get(src, src)}", persist=src != "replay",
                        session_dir=str(session), fresh=args.yeni_oturum, source_name=adlar.get(src, src))
    try:
        runner.run(source)
    except KeyboardInterrupt:
        print("durduruldu")
    except Exception:
        import traceback
        print("HATA: canlı trade durdu. Ayrıntı:")
        traceback.print_exc(file=sys.stdout)
        sys.exit(2)


def cmd_fetch(cfg, args):
    from algo.bloomberg import fetch_history

    paths = fetch_history(cfg.data.raw_dir, args.days, cfg.live.ticker, full=args.full)
    print(f"{len(paths)} dosya → {cfg.data.raw_dir}")


def cmd_excel_template(cfg, args):
    from algo.bloomberg import make_excel_template

    p = make_excel_template(str(ROOT / "bloomberg" / "EURUSD_bloomberg_sablon.xlsx"), cfg.live.ticker, args.days or 120)
    print(f"Şablon: {p}")


def cmd_depth_calibrate(cfg, args):
    from PIL import Image

    from algo.depth.capture import grab
    from algo.depth.reader import DepthLayout, annotate, calibrate, read_depth

    img = Image.open(args.image) if args.image else grab()
    box = [int(v) for v in args.box.split(",")] if args.box else [0, 0, 0, 0]
    layout = calibrate(img, DepthLayout(box=box), cfg.depth.levels)
    layout.save(cfg.depth.layout_path)
    snap = read_depth(img, layout)
    out = annotate(img, layout, str(Path(cfg.report.out_dir) / "depth_kalibrasyon.png"))
    print(f"Layout → {cfg.depth.layout_path}\nKontrol görüntüsü → {out}\nOkunan: {json.dumps(snap.row(cfg.depth.top_levels))}")


def cmd_depth_capture(cfg, args):
    from algo.depth.capture import capture_loop

    try:
        capture_loop(cfg.depth, cfg.data.depth_dir, use_ocr=not args.no_ocr, seconds=args.seconds)
    except KeyboardInterrupt:
        print("durduruldu")


COMMANDS = {"sample": cmd_sample, "check": cmd_check, "train": cmd_train, "paper": cmd_paper, "live": cmd_live,
            "fetch": cmd_fetch, "excel-template": cmd_excel_template,
            "depth-calibrate": cmd_depth_calibrate, "depth-capture": cmd_depth_capture}


def main():
    ap = argparse.ArgumentParser(description="EURUSD algo: öneri + sanal trade + P&L")
    ap.add_argument("cmd", choices=[*COMMANDS, "all", "deneme", "guncelle"])
    ap.add_argument("--config", help="ayar JSON dosyası")
    ap.add_argument("--data", help="veri klasörü (varsayılan data/raw, boşsa data/sample)")
    ap.add_argument("--days", type=int, default=None, help="sample/fetch/excel-template: gün sayısı")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--start", help="paper: başlangıç tarihi (varsayılan: test dönemi başı)")
    ap.add_argument("--speed", type=float, default=0.0, help="paper/replay: oynatma hızı (0 = en hızlı)")
    ap.add_argument("--source", choices=["excel", "blpapi", "replay"], help="live: veri kaynağı")
    ap.add_argument("--book", help="live excel: çalışma kitabı adı/yolu")
    ap.add_argument("--box", help="depth-calibrate: tile kutusu sol,üst,genişlik,yükseklik (piksel)")
    ap.add_argument("--image", help="depth-calibrate: ekran yerine bu görüntüyü kullan")
    ap.add_argument("--no-ocr", action="store_true", help="depth-capture: sadece çubuk yükseklikleri")
    ap.add_argument("--seconds", type=float, help="depth-capture: bu kadar saniye sonra dur")
    ap.add_argument("--yeni-oturum", dest="yeni_oturum", action="store_true",
                    help="live: sanal hesabı sıfırla, P&L 0'dan başlasın (eski oturum outputs/canli/arsiv'e)")
    ap.add_argument("--full", action="store_true", help="fetch: depoyu yok sayıp son --days günü baştan çek")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.cmd in ("sample", "fetch") and args.days is None:
        args.days = 40 if args.cmd == "sample" else 120
    if args.cmd == "all":
        cmd_train(cfg, args)
        cmd_paper(cfg, args)
    elif args.cmd == "guncelle":   # Bloomberg'den eksik kısmı çek + eğit + sanal trade
        args.days = args.days or 120
        cmd_fetch(cfg, args)
        cmd_train(cfg, args)
        cmd_paper(cfg, args)
    elif args.cmd == "deneme":   # Bloomberg'siz uçtan uca deneme: sentetik veri (yoksa üretir) + eğitim + sanal trade
        if not data_files(str(SAMPLE_DIR), cfg.data.file_glob):
            args.days = args.days or 40
            cmd_sample(cfg, args)
        args.data = str(SAMPLE_DIR)
        cmd_train(cfg, args)
        cmd_paper(cfg, args)
    else:
        COMMANDS[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
