"""GS market depth tile'ını ekran görüntüsünden okur.

Tile yapısı (yüklenen fotoğraftaki gibi):
  - solda 8 bid seviyesi, sağda 8 ask seviyesi, ortada en iyi SELL / BUY fiyatı
  - her seviyede mavi bir çubuk (o seviyedeki likidite),
  - çubuğun üstünde kümülatif miktar (milyon EUR; en iyi fiyattan dışarı doğru artar),
  - altında fiyat (son 3 hane, ör. 16₂ = 1.07162).

İki ölçüm yolu vardır, ikisi de aynı çıktıyı verir:
  1. Çubuk yükseklikleri (piksel sayma). Hızlı, OCR gerektirmez, her zaman çalışır.
  2. Kümülatif miktar rakamları (OCR, pytesseract kuruluysa). Tutarlıysa (dışa doğru artan) tercih edilir,
     tutarsızsa 1'e düşülür.

Kalibrasyon (`calibrate`) tile içindeki 16 kolonun yerini bir kez bulur ve `depth_layout.json`'a yazar;
sonraki okumalar bu kolonları kullanır, böylece boş (çubuksuz) bir seviye de doğru yerde kalır.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

try:  # isteğe bağlı
    import pytesseract  # type: ignore
except Exception:  # pragma: no cover
    pytesseract = None


@dataclass
class DepthLayout:
    # Ekrandaki tile kutusu: [sol, üst, genişlik, yükseklik] piksel. Görüntü dosyasıyla çalışırken görüntü içi.
    box: list = field(default_factory=lambda: [0, 0, 0, 0])
    # Kutu yüksekliğine göre bantlar (0 = üst, 1 = alt)
    size_band: list = field(default_factory=lambda: [0.17, 0.27])    # kümülatif miktar rakamları
    bar_band: list = field(default_factory=lambda: [0.27, 0.70])     # mavi çubuklar
    price_band: list = field(default_factory=lambda: [0.71, 0.82])   # seviye fiyatları
    # Kalibrasyonda bulunan kolonlar, kutuya göre x aralıkları (piksel). bid: içten dışa değil, soldan sağa.
    bid_cols: list = field(default_factory=list)
    ask_cols: list = field(default_factory=list)
    blue_min_diff: int = 35           # mavi piksel: B - R > bu ve B >= G

    def save(self, path: str) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2))

    @classmethod
    def load(cls, path: str) -> "DepthLayout":
        return cls(**json.loads(Path(path).read_text()))


@dataclass
class DepthSnapshot:
    bid: list           # en iyi fiyattan dışa doğru seviye büyüklükleri (OCR: milyon EUR, değilse çubuk yüksekliği 0-1)
    ask: list
    source: str         # "ocr" veya "bars"
    bid_cum_ocr: list | None = None
    ask_cum_ocr: list | None = None

    def imbalance(self, top: int | None = None) -> float:
        b = float(np.sum(self.bid[:top])) if top else float(np.sum(self.bid))
        a = float(np.sum(self.ask[:top])) if top else float(np.sum(self.ask))
        return (b - a) / (b + a) if (b + a) > 0 else 0.0

    def row(self, top: int = 3) -> dict:
        r = {"source": self.source, "imb_top": round(self.imbalance(top), 4), "imb_all": round(self.imbalance(), 4)}
        for i, v in enumerate(self.bid):
            r[f"b{i+1}"] = round(float(v), 4)
        for i, v in enumerate(self.ask):
            r[f"a{i+1}"] = round(float(v), 4)
        return r


def _to_array(img) -> np.ndarray:
    a = np.asarray(img.convert("RGB") if hasattr(img, "convert") else img)
    return a[..., :3].astype(np.int16)


def _blue_mask(a: np.ndarray, diff: int) -> np.ndarray:
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return ((b - r) > diff) & (b >= g)


def _crop_box(a: np.ndarray, box) -> np.ndarray:
    x, y, w, h = box
    if w <= 0 or h <= 0:
        return a
    return a[y:y + h, x:x + w]


def _band(tile: np.ndarray, frac) -> tuple[int, int]:
    h = tile.shape[0]
    return int(frac[0] * h), int(frac[1] * h)


def _runs(cols: np.ndarray, min_w: int) -> list[tuple[int, int]]:
    out, s = [], None
    for i, c in enumerate(cols):
        if c and s is None:
            s = i
        elif not c and s is not None:
            if i - s >= min_w:
                out.append((s, i))
            s = None
    if s is not None and len(cols) - s >= min_w:
        out.append((s, len(cols)))
    return out


def _grid(runs: list[tuple[int, int]], n: int, side: str) -> list[list[int]]:
    """Eksik çubuk varsa n kolonluk eşit aralıklı ızgarayı tamamlar (bid: dış sol → iç sağ)."""
    if len(runs) == n:
        return [list(r) for r in runs]
    if len(runs) < 2:
        raise ValueError(f"{side}: yeterli çubuk bulunamadı ({len(runs)})")
    w = int(np.median([e - s for s, e in runs]))
    pitch = float(np.min(np.diff([s for s, _ in runs])))   # komşu iki çubuk arası mesafe
    if side == "bid":   # en iyi seviye en sağda: sağdan sola
        end = runs[-1][1]
        return [[int(end - (n - i) * pitch), int(end - (n - i) * pitch + w)] for i in range(n)]
    start = runs[0][0]
    return [[int(start + i * pitch), int(start + i * pitch + w)] for i in range(n)]


def calibrate(img, layout: DepthLayout | None = None, levels: int = 8) -> DepthLayout:
    """Tile kutusu içinde 2×levels kolonu bulur. Çubukların çoğu görünür olduğunda çalıştırın."""
    layout = layout or DepthLayout()
    a = _crop_box(_to_array(img), layout.box)
    if layout.box[2] <= 0:
        layout.box = [0, 0, a.shape[1], a.shape[0]]
    y0, y1 = _band(a, layout.bar_band)
    m = _blue_mask(a[y0:y1], layout.blue_min_diff)
    cols = m.sum(0) > max(2, 0.01 * (y1 - y0))
    runs = _runs(cols, min_w=max(4, a.shape[1] // 100))
    if len(runs) < 4:
        raise ValueError(f"Mavi çubuk bulunamadı (bulunan: {len(runs)}). Kutu (box) doğru mu?")
    # orta boşluk: ardışık çubuklar arasındaki en büyük boşluk bid ile ask'i ayırır
    gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)]
    k = int(np.argmax(gaps)) + 1
    layout.bid_cols = _grid(runs[:k], levels, "bid")
    layout.ask_cols = _grid(runs[k:], levels, "ask")
    return layout


def _heights(bars: np.ndarray, cols: list, diff: int) -> list[float]:
    m = _blue_mask(bars, diff)
    h = m.shape[0]
    out = []
    for s, e in cols:
        s2, e2 = s + (e - s) // 5, e - (e - s) // 5            # kenarlardan kaçın
        frac = m[:, max(s2, 0):max(e2, s2 + 1)].mean(1) if e2 > s2 else np.zeros(h)
        out.append(float((frac > 0.5).sum()) / h)   # mavi satır sayısı (kenar çizgilerine dayanıklı)
    return out


def _ocr_int(gray: np.ndarray) -> int | None:
    if pytesseract is None or gray.size == 0:
        return None
    from PIL import Image, ImageOps

    g = gray.astype(float)
    rng = np.ptp(g)
    if rng < 20:
        return None
    g = (g - g.min()) / rng
    dark_text = g.mean() > 0.5               # açık zemin üzerinde koyu yazı mı?
    b = (g < 0.5) if dark_text else (g > 0.5)
    im = Image.fromarray(np.where(b, 0, 255).astype(np.uint8))
    im = ImageOps.expand(im.resize((im.width * 3, im.height * 3)), 15, fill=255)
    txt = pytesseract.image_to_string(im, config="--psm 7 -c tessedit_char_whitelist=0123456789")
    txt = "".join(ch for ch in txt if ch.isdigit())
    return int(txt) if txt else None


def _ocr_cum(tile: np.ndarray, band, cols) -> list | None:
    y0, y1 = _band(tile, band)
    gray = tile[y0:y1].mean(-1)
    vals = [_ocr_int(gray[:, s:e]) for s, e in cols]
    return vals if all(v is not None for v in vals) else None


def _levels_from_cum(cum: list) -> list | None:
    """Kümülatif (içten dışa) → seviye büyüklükleri; dışa doğru artmıyorsa None."""
    c = np.asarray(cum, dtype=float)
    if np.any(np.diff(c) < 0) or c[0] <= 0:
        return None
    return list(np.diff(np.concatenate([[0.0], c])))


def read_depth(img, layout: DepthLayout, use_ocr: bool = True) -> DepthSnapshot:
    tile = _crop_box(_to_array(img), layout.box)
    if not layout.bid_cols:
        layout = calibrate(img, layout)
    y0, y1 = _band(tile, layout.bar_band)
    bars = tile[y0:y1]
    # bid kolonları soldan sağa (dış → iç); çıktı içten dışa olsun
    hb = _heights(bars, layout.bid_cols, layout.blue_min_diff)[::-1]
    ha = _heights(bars, layout.ask_cols, layout.blue_min_diff)
    snap = DepthSnapshot(hb, ha, "bars")
    if use_ocr and pytesseract is not None:
        cb = _ocr_cum(tile, layout.size_band, layout.bid_cols)
        ca = _ocr_cum(tile, layout.size_band, layout.ask_cols)
        if cb and ca:
            cb = cb[::-1]
            snap.bid_cum_ocr, snap.ask_cum_ocr = cb, ca
            lb, la = _levels_from_cum(cb), _levels_from_cum(ca)
            if lb and la:
                snap.bid, snap.ask, snap.source = lb, la, "ocr"
    return snap


def annotate(img, layout: DepthLayout, out_path: str) -> str:
    """Kalibrasyonu gözle kontrol için: kutu, bantlar ve kolonlar çizilmiş PNG."""
    from PIL import ImageDraw

    im = img.convert("RGB").copy()
    d = ImageDraw.Draw(im)
    x, y, w, h = layout.box
    d.rectangle([x, y, x + w, y + h], outline=(255, 0, 0), width=3)
    for band, col in ((layout.size_band, (255, 160, 0)), (layout.bar_band, (0, 200, 0)), (layout.price_band, (200, 0, 200))):
        d.rectangle([x, y + band[0] * h, x + w, y + band[1] * h], outline=col, width=2)
    for cols, col in ((layout.bid_cols, (0, 160, 0)), (layout.ask_cols, (220, 0, 0))):
        for s, e in cols:
            d.rectangle([x + s, y + layout.bar_band[0] * h, x + e, y + layout.bar_band[1] * h], outline=col, width=2)
    im.save(out_path)
    return out_path
