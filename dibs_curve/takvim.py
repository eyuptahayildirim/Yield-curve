"""Türkiye iş günü takvimi, fiyat günü ve valör.

Kural (DİBS trader pratiği):
* Fiyat günü = çalıştırma günü ya da ondan önceki son iş günü. Hafta sonu/tatilde çalıştırınca
  fiyatlar son iş gününden kalır; kaynak şelalesindeki "LAST_UPDATE_DT güncel mi" kontrolü bu güne göre yapılır.
* Valör = fiyat günü + settle_lag_days iş günü (T+1 varsayılan), en erken çalıştırmadan sonraki ilk iş
  günü. T+1: pazartesi çalıştırınca salı; cumartesi/pazar (cuma fiyatı) pazartesi; pazartesi tatilse salı.
  T+0: iş günü o gün; hafta sonu pazartesi.
* Geçmişte her fiyat günü d için valör = d + settle_lag_days iş günü.

Tatiller kurulum klasöründeki tatiller.csv'den okunur (panelden düzenlenir). Dosya yoksa aşağıdaki
yerleşik liste kullanılır. Yarım günler (arife, 28 Ekim) iş günü sayılır: piyasa öğlene kadar açıktır ve
takas yapılır; tam gün kapalı saymak isterseniz türünü "tam" yapın.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "tatiller.csv"

GUNLER = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]

_SABIT = [("01-01", "Yılbaşı"), ("04-23", "Ulusal Egemenlik ve Çocuk Bayramı"), ("05-01", "Emek ve Dayanışma Günü"),
          ("05-19", "Atatürk'ü Anma, Gençlik ve Spor Bayramı"), ("07-15", "Demokrasi ve Milli Birlik Günü"),
          ("08-30", "Zafer Bayramı"), ("10-29", "Cumhuriyet Bayramı")]
# Diyanet takvimi: (arife, ilk gün, gün sayısı)
_DINI = {
    2024: [("2024-04-09", "2024-04-10", 3, "Ramazan Bayramı"), ("2024-06-15", "2024-06-16", 4, "Kurban Bayramı")],
    2025: [("2025-03-29", "2025-03-30", 3, "Ramazan Bayramı"), ("2025-06-05", "2025-06-06", 4, "Kurban Bayramı")],
    2026: [("2026-03-19", "2026-03-20", 3, "Ramazan Bayramı"), ("2026-05-26", "2026-05-27", 4, "Kurban Bayramı")],
    2027: [("2027-03-08", "2027-03-09", 3, "Ramazan Bayramı"), ("2027-05-15", "2027-05-16", 4, "Kurban Bayramı")],
}
DINI_SON_YIL = max(_DINI)


def default_rows() -> list[dict]:
    """Yerleşik tatil listesi: 2024-2027 (dini bayramlar Diyanet takvimine göre; sonrası için panelden ekleyin)."""
    rows = {}
    for y in range(min(_DINI), DINI_SON_YIL + 1):
        for md, ad in _SABIT:
            rows[f"{y}-{md}"] = (ad, "tam")
        rows[f"{y}-10-28"] = ("Cumhuriyet Bayramı arifesi", "yarım")
        for arife, ilk, n, ad in _DINI[y]:
            rows[arife] = (f"{ad} arifesi", "yarım")
            d0 = dt.date.fromisoformat(ilk)
            for k in range(n):
                d = (d0 + dt.timedelta(days=k)).isoformat()
                prev = rows.get(d)
                rows[d] = (f"{ad} {k + 1}. gün" + (f" / {prev[0]}" if prev and prev[1] == "tam" else ""), "tam")
    return [{"tarih": d, "açıklama": a, "tür": t} for d, (a, t) in sorted(rows.items())]


def read_rows(path: Path = FILE) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return default_rows()
    out = []
    with path.open(encoding="utf-8-sig") as f:
        lines = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
    for r in csv.DictReader(lines):
        d = (r.get("tarih") or "").strip()
        if not d:
            continue
        try:
            d = dt.date.fromisoformat(d[:10]).isoformat()
        except ValueError:
            continue
        tur = (r.get("tür") or r.get("tur") or "tam").strip().lower()
        out.append({"tarih": d, "açıklama": (r.get("açıklama") or r.get("aciklama") or "").strip(),
                    "tür": "yarım" if tur.startswith("yar") else "tam"})
    return sorted(out, key=lambda x: x["tarih"])


HEADER = ("# Türkiye resmi tatilleri — iş günü ve valör hesabı için. tür: tam (piyasa kapalı) / yarım (iş günü sayılır).\n"
          "# Dini bayramları Diyanet takvimi yayımlandıkça ekleyin. Hafta sonları ayrıca yazılmaz.\n")


def write_rows(rows: list[dict], path: Path = FILE) -> list[dict]:
    clean = {}
    for r in rows:
        d = str(r.get("tarih", "")).strip()
        if not d:
            continue
        try:
            d = dt.date.fromisoformat(d[:10]).isoformat()
        except ValueError as e:
            raise ValueError(f"geçersiz tarih: {d!r} (YYYY-AA-GG)") from e
        tur = str(r.get("tür", "tam")).strip().lower()
        clean[d] = {"tarih": d, "açıklama": str(r.get("açıklama", "")).strip(),
                    "tür": "yarım" if tur.startswith("yar") else "tam"}
    out = [clean[k] for k in sorted(clean)]
    with Path(path).open("w", encoding="utf-8", newline="") as f:
        f.write(HEADER)
        w = csv.DictWriter(f, fieldnames=["tarih", "açıklama", "tür"])
        w.writeheader()
        w.writerows(out)
    _CACHE.clear()
    return out


class TrCalendar:
    def __init__(self, rows: list[dict] | None = None):
        rows = default_rows() if rows is None else rows
        self.rows = rows
        self.info = {dt.date.fromisoformat(r["tarih"]): (r["açıklama"], r["tür"]) for r in rows}
        self.full = sorted(d for d, (_, t) in self.info.items() if t == "tam")
        self._np = np.array(self.full, dtype="datetime64[D]")

    @staticmethod
    def _d(x) -> dt.date:
        return pd.Timestamp(x).date()

    def is_business_day(self, x) -> bool:
        d = self._d(x)
        return d.weekday() < 5 and self.info.get(d, ("", "yarım"))[1] != "tam"

    def holiday_name(self, x) -> str | None:
        r = self.info.get(self._d(x))
        return r[0] if r else None

    def prev_or_same(self, x) -> pd.Timestamp:
        return pd.Timestamp(np.busday_offset(np.datetime64(self._d(x)), 0, roll="backward", holidays=self._np))

    def next_or_same(self, x) -> pd.Timestamp:
        return pd.Timestamp(np.busday_offset(np.datetime64(self._d(x)), 0, roll="forward", holidays=self._np))

    def add(self, x, n: int) -> pd.Timestamp:
        """x'ten (iş günü değilse sonraki iş gününden) n iş günü sonrası."""
        return pd.Timestamp(np.busday_offset(np.datetime64(self._d(x)), int(n), roll="forward", holidays=self._np))

    def settle(self, price_day, lag: int = 0) -> pd.Timestamp:
        return self.add(price_day, max(int(lag or 0), 0))

    def covered_until(self) -> int:
        """Dini bayramların listede olduğu son yıl."""
        ys = [d.year for d, (a, _) in self.info.items() if "Bayram" in a and ("Ramazan" in a or "Kurban" in a)]
        return max(ys) if ys else 0


_CACHE: dict = {}


def get_calendar(path: Path = FILE) -> TrCalendar:
    key = str(path)
    try:
        mtime = Path(path).stat().st_mtime
    except OSError:
        mtime = None
    hit = _CACHE.get(key)
    if hit is None or hit[0] != mtime:
        hit = (mtime, TrCalendar(read_rows(path)))
        _CACHE[key] = hit
    return hit[1]


def fmt(d) -> str:
    if d is None:
        return "-"
    d = pd.Timestamp(d)
    return f"{GUNLER[d.weekday()]} {d.strftime('%d.%m.%Y')}"


def _day_kind(cal: TrCalendar, d) -> str:
    d = pd.Timestamp(d)
    name = cal.holiday_name(d)
    if d.weekday() >= 5:
        return "hafta sonu" + (f" ({name})" if name else "")
    if name and not cal.is_business_day(d):
        return f"tatil: {name}"
    if name:
        return f"iş günü (yarım gün: {name})"
    return "iş günü"


def date_process(now=None, cfg=None, cal: TrCalendar | None = None) -> dict:
    """Çalıştırma anı -> fiyat günü -> valör. Panelde ve konsolda gösterilir."""
    now = pd.Timestamp(now or dt.datetime.now())
    cal = cal or get_calendar()
    lag = int(getattr(cfg, "settle_lag_days", 0) or 0)
    run_day = now.normalize()
    price_day = cal.prev_or_same(run_day)
    first_open = cal.next_or_same(run_day)
    # valör = fiyat günü + T+lag iş günü; en erken çalıştırmadan sonraki ilk iş günü.
    # T+1: pazartesi -> salı; cumartesi (cuma fiyatı) -> pazartesi. T+0: pazartesi -> pazartesi; cumartesi -> pazartesi.
    valor = max(first_open, cal.add(price_day, lag))
    notes = []
    if price_day != run_day:
        notes.append(f"{fmt(run_day)} {_day_kind(cal, run_day)}: fiyatlar son iş gününden ({fmt(price_day)}) kalır; "
                     f"kaynak şelalesi 'güncel' sayarken bu günü kullanır.")
    if first_open != run_day:
        skipped = []
        d = run_day
        while d < first_open:
            if d.weekday() < 5:
                skipped.append(f"{fmt(d)} ({cal.holiday_name(d) or 'tatil'})")
            d += pd.Timedelta(days=1)
        why = "; ".join(skipped)
        notes.append(f"Valör ilk iş günü olan {fmt(first_open)}" + (f" — atlanan tatil: {why}" if why else "") + ".")
    if lag:
        notes.append(f"Valör T+{lag}: fiyat günü {fmt(price_day)} + {lag} iş günü = {fmt(valor)}.")
    ppk_next = None
    if cfg is not None:
        eff = [pd.Timestamp(x) for x in getattr(cfg, "ppk_dates", [])]
        fut = [x for x in eff if x >= valor]
        ppk_next = min(fut) if fut else None
    warn = []
    cov = cal.covered_until()
    if max(valor.year, run_day.year) > cov or (valor.month >= 10 and valor.year == cov):
        warn.append(f"Tatil listesinde dini bayramlar {cov} yılına kadar var; {cov + 1} bayramlarını Takvim sayfasından ekleyin.")
    return {
        "çalıştırma": now.strftime("%Y-%m-%d %H:%M"), "çalıştırma_metin": f"{fmt(now)} {now.strftime('%H:%M')}",
        "çalıştırma_günü": _day_kind(cal, run_day),
        "fiyat_günü": price_day.date().isoformat(), "fiyat_günü_metin": fmt(price_day),
        "valör": valor.date().isoformat(), "valör_metin": fmt(valor), "valör_gecikmesi": lag,
        "valör_gün_farkı": int((valor - price_day).days),
        "sonraki_ppk": ppk_next.date().isoformat() if ppk_next is not None else None,
        "sonraki_ppk_metin": fmt(ppk_next) if ppk_next is not None else "-",
        "notlar": notes, "uyarılar": warn, "takvim_kapsamı": cov,
    }
