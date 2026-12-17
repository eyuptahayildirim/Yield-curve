"""Ekrandan sürekli derinlik okuma döngüsü (GS tile'ı açık olan Windows makinesinde).

    python main.py depth-calibrate --box 193,500,1607,465     # ekran görüntüsü alır, kolonları bulur
    python main.py depth-calibrate --image ekran.png --box …   # kayıtlı bir görüntüyle
    python main.py depth-capture                               # saniyede `hz` kare okur, CSV'ye yazar

Çıktı: data/depth/depth_YYYYMMDD.csv (UTC zaman, imb_top, imb_all, b1..b8, a1..a8) ve
data/depth/latest.json (canlı motor en son değeri buradan okur).
"""
from __future__ import annotations

import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import DepthConfig
from .reader import DepthLayout, read_depth


def grab(box: list | None = None):
    """Ekran görüntüsü (PIL). box verilirse sadece o bölge (daha hızlı)."""
    import mss  # pip install mss
    from PIL import Image

    with mss.mss() as sct:
        mon = sct.monitors[0] if not box or box[2] <= 0 else {"left": box[0], "top": box[1], "width": box[2], "height": box[3]}
        shot = sct.grab(mon)
        return Image.frombytes("RGB", shot.size, shot.rgb)


def capture_loop(cfg: DepthConfig, out_dir: str, use_ocr: bool = True, seconds: float | None = None,
                 log=print) -> None:
    layout = DepthLayout.load(cfg.layout_path)
    # Ekrandan sadece kutuyu alacağımız için okuyucuya kutunun (0,0)'dan başladığını söyle
    local = DepthLayout(**{**layout.__dict__, "box": [0, 0, layout.box[2], layout.box[3]]})
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    period = 1.0 / max(cfg.hz, 0.1)
    t_end = time.time() + seconds if seconds else None
    last_key, n, n_fail = None, 0, 0
    log(f"Derinlik okunuyor: kutu {layout.box}, {cfg.hz} Hz, OCR {'açık' if use_ocr else 'kapalı'} → {out}")
    while t_end is None or time.time() < t_end:
        t0 = time.time()
        try:
            snap = read_depth(grab(layout.box), local, use_ocr=use_ocr)
            n_fail = 0
        except Exception as e:  # pencere kapandı / taşındı vb.
            n_fail += 1
            if n_fail in (1, 10, 100):
                log(f"[uyarı] okunamadı: {e}")
            time.sleep(1.0)
            continue
        now = datetime.now(timezone.utc)
        row = {"timestamp_utc": now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], **snap.row(cfg.top_levels)}
        key = tuple(v for k, v in row.items() if k != "timestamp_utc")
        if key != last_key:          # sadece değişince yaz
            p = out / f"depth_{now:%Y%m%d}.csv"
            new = not p.exists()
            with p.open("a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(row))
                if new:
                    w.writeheader()
                w.writerow(row)
            last_key = key
            n += 1
        (out / "latest.json").write_text(json.dumps(row))
        if n and n % 500 == 0:
            log(f"{n} değişim yazıldı; son: imb_top {row['imb_top']:+.3f} ({row['source']})")
        time.sleep(max(0.0, period - (time.time() - t0)))


def load_depth(depth_dir: str, start=None) -> pd.DataFrame | None:
    files = sorted(Path(depth_dir).glob("depth_*.csv"))
    if not files:
        return None
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df.index = pd.to_datetime(df.pop("timestamp_utc"), format="ISO8601", utc=True)
    df = df.sort_index()
    if start is not None:
        df = df[df.index >= start]
    return df


def latest(depth_dir: str, max_age_sec: int = 120) -> dict | None:
    p = Path(depth_dir) / "latest.json"
    if not p.exists():
        return None
    row = json.loads(p.read_text())
    ts = pd.Timestamp(row["timestamp_utc"], tz="UTC")
    if (pd.Timestamp.now(tz="UTC") - ts).total_seconds() > max_age_sec:
        return None
    return row
