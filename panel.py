"""DİBS eğri paneli — tarayıcıda açılan yerel kontrol paneli.

    0_Panel.bat   (ya da: python panel.py)

Panelden: kâğıt listesi (BOND.xlsx), olaylar (events.csv), PPK tarihleri ve senaryoları, ayarlar
(ayarlar.json) düzenlenir; tek düğmeyle Bloomberg çekimi + eğri + rapor çalıştırılır; sonuçlar
(eğri, bulut, rich/cheap, likit olmayan fiyatlar, PPK, fiyat kaynakları, kalite) panelde görünür.

Yalnızca bu bilgisayardan erişilir (127.0.0.1). Ek paket gerektirmez (Python standart kütüphanesi).
Kapatmak için bu pencereyi kapatın.
"""
from __future__ import annotations

import atexit
import csv
import datetime as dt
import http.server
import importlib
import io
import json
import math
import os
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "panel"
OUT = ROOT / "output"
OUT_SYN = ROOT / "output_synthetic"
LOG_FILE = OUT / "son_calisma.log"
EUR_OUT = ROOT / "eurusd_algo" / "outputs"   # EURUSD algo sonuçları (sanal trade)
sys.path.insert(0, str(ROOT))

from dibs_curve.ayarlar import parse_number  # noqa: E402  (Türkçe/İngilizce sayı yazımı)

JOBS = {
    "egri": ("Bloomberg: eğri + rapor (tam)", ["run_bloomberg.py"],
             "Fiyatları çeker (ISL1 → BGN → BVAL), eğriyi ve bulutu kurar, rich/cheap, likit olmayan fiyatlar, "
             "PPK, backtest ve Excel raporunu üretir."),
    "egri_hizli": ("Bloomberg: eğri (hızlı)", ["run_bloomberg.py", "--no-backtest"],
                   "Aynısı, backtest'siz — gün içinde hızlı güncelleme için."),
    "fiyat": ("Bloomberg: yalnızca fiyat kontrolü", ["fiyat_kontrol.py"],
              "Fiyat gününün (hafta sonu: son iş günü) fiyatlarını çeker ve fiyat kontrol Excel'ini yazar "
              "(eğri kurmaz, birkaç saniye)."),
    "kontrol": ("Kurulum ve veri kontrolü", ["kontrol.py"],
                "Bloomberg bağlantısı, kimlikler, fiyat kaynakları, kupon/valör, çıpa ve eğri uyumu."),
    "deneme": ("Sentetik deneme (Bloomberg'siz)", ["demo_synthetic.py"],
               "Gerçek olmayan bir piyasayla bütün sistemi dener; Bloomberg gerektirmez."),
    "timesfm": ("TimesFM kurulumu (isteğe bağlı)", ["timesfm_kur.py"],
                "Google TimesFM 2.5 eğri tahmin modelini ayrı bir Python 3.11 ortamına kurar (~3 GB, birkaç dakika). "
                "Anaconda ortamına dokunmaz. Sonraki eğri çalıştırmasında tahmine ve geri teste girer."),
    "eurusd_deneme": ("EURUSD algo: sentetik deneme", ["eurusd_algo/main.py", "deneme"],
                      "EURUSD algosunu Bloomberg'siz, sentetik veriyle dener: eğitim + sanal trade. "
                      "Sonuç: eurusd_algo/outputs/pnl.html"),
    "eurusd_bbg": ("EURUSD algo: Bloomberg güncelle + sanal trade", ["eurusd_algo/main.py", "guncelle"],
                   "1 dk bid/ask verisinin sadece eksik kısmını çeker, modeli eğitir, sanal trade P&L sayfasını "
                   "yeniler (eurusd_algo/outputs/pnl.html). Gerçek emir göndermez."),
}
EVENT_TYPES = ["TCMB_ALIM", "HAZINE_GERI_ALIM", "HAZINE_IHRAC", "REJIM"]
EVENT_COLS = ["date", "isin", "type", "amount_mn", "yield_pct", "note"]
SCN_COLS = ["ppk_date", "change_bp", "prob"]


# ====================================================================== EURUSD algo sonuçları
def _csv_table(path: Path, last: int | None = None) -> dict | None:
    """CSV'yi panel tablosu biçimine çevirir ({columns, rows}); sayılar sayı olarak."""
    if not path.exists():
        return None
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return None
    cols, body = rows[0], rows[1:]
    if last:
        body = body[-last:]

    def conv(x):
        if x in ("", "nan", "NaN", "None"):
            return None
        try:
            return float(x)
        except ValueError:
            return x
    return {"columns": cols, "rows": [[conv(x) for x in r] for r in body]}


def _json_safe(o):
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_json_safe(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):   # numpy sayıları
        try:
            return _json_safe(o.item())
        except Exception:
            return str(o)
    return o


def _json_file(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def eurusd_ozet() -> dict:
    return {
        "var": (EUR_OUT / "summary.json").exists(),
        "ozet": _json_file(EUR_OUT / "summary.json"),
        "calisma": _json_file(EUR_OUT / "run_info.json"),
        "model": _json_file(EUR_OUT / "model_report.json"),
        "gunluk": _csv_table(EUR_OUT / "daily_pnl.csv"),
        "islemler": _csv_table(EUR_OUT / "trades.csv"),
        "sinyaller": _csv_table(EUR_OUT / "signals.csv", last=30),
    }


# ====================================================================== EURUSD canlı sanal trade (ayrı süreç)
EUR_LIVE = EUR_OUT / "canli"
LIVE_SOURCES = {"blpapi": "Bloomberg API", "excel": "Bloomberg Excel (açık çalışma kitabı)", "replay": "Prova (kayıttan, Bloomberg'siz)"}


class LiveTrade:
    """Canlı sanal trade programı panelin işlerinden bağımsız çalışır (saatlerce açık kalır);
    bu sırada eğri ya da EURUSD eğitimi çalıştırılabilir."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.source = None
        self.started = None
        self.rc = None
        self.log_path = EUR_LIVE / "log.txt"

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, source: str) -> None:
        with self.lock:
            if self.running:
                raise RuntimeError("Canlı trade zaten çalışıyor")
            if source not in LIVE_SOURCES:
                raise RuntimeError(f"Bilinmeyen kaynak: {source}")
            if not (EUR_OUT / "model_params.json").exists():
                raise RuntimeError("Önce model eğitilmeli: EURUSD algo sayfasında 'Bloomberg'den güncelle' ya da 'Sentetik deneme'.")
            EUR_LIVE.mkdir(parents=True, exist_ok=True)
            args = ["eurusd_algo/main.py", "live", "--source", source, "--yeni-oturum"]
            if source == "replay":
                args += ["--speed", "120"]   # prova: 1 dakika = 0,5 saniye
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            kw = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}
            logf = open(self.log_path, "w", encoding="utf-8")
            logf.write(f"[{dt.datetime.now():%H:%M:%S}] Canlı sanal trade başlatıldı: {LIVE_SOURCES[source]}\n")
            logf.flush()
            self.proc = subprocess.Popen([sys.executable, "-u", *args], cwd=str(ROOT), env=env,
                                         stdout=logf, stderr=subprocess.STDOUT, **kw)
            logf.close()
            self.source, self.started, self.rc = source, dt.datetime.now(), None

    def stop(self) -> None:
        with self.lock:
            if not self.running:
                return
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.rc = self.proc.returncode
            try:
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(f"[{dt.datetime.now():%H:%M:%S}] Durduruldu.\n")
            except OSError:
                pass

    def _durum(self):
        # canlı program dosyayı tam o an yeniliyorsa okuma başarısız olabilir: son iyi kopyayı göster
        # canlı program her seferinde yeni dosya yazar (ekran/durum_*.json): en yenisini oku
        dosyalar = sorted((EUR_LIVE / "ekran").glob("durum_*.json"), reverse=True)[:3]
        if not dosyalar and (EUR_LIVE / "durum.json").exists():     # eski sürüm
            dosyalar = [EUR_LIVE / "durum.json"]
        if not dosyalar:
            self._son_durum = None
        for f in dosyalar:
            d = _json_file(f)
            if d is not None:
                self._son_durum = d
                break
        return getattr(self, "_son_durum", None)

    def status(self) -> dict:
        lines = []
        if self.log_path.exists():
            try:
                lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            except OSError:
                pass
        if self.proc is not None and not self.running and self.rc is None:
            self.rc = self.proc.returncode
        return {"calisiyor": self.running, "kaynak": self.source, "kaynak_ad": LIVE_SOURCES.get(self.source),
                "basladi": self.started.strftime("%H:%M:%S") if self.started else None, "rc": self.rc,
                "kaynaklar": LIVE_SOURCES, "log": lines, "durum": self._durum()}


LIVE = LiveTrade()
atexit.register(LIVE.stop)   # panel penceresi kapanırken canlı trade de dursun


# ====================================================================== iş (arka planda çalışan program)
class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.key = None
        self.title = ""
        self.started = None
        self.ended = None
        self.rc = None
        self.lines: list[str] = []

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, key: str) -> None:
        with self.lock:
            if self.running:
                raise RuntimeError(f"Şu an çalışan bir iş var: {self.title}")
            title, args, _ = JOBS[key]
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", MPLBACKEND="Agg")
            kw = {}
            if os.name == "nt":
                kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self.proc = subprocess.Popen([sys.executable, "-u", *args], cwd=str(ROOT), env=env,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
            self.key, self.title, self.rc, self.ended = key, title, None, None
            self.started = dt.datetime.now()
            self.lines = [f"[{self.started:%H:%M:%S}] {title} başladı: python {' '.join(args)}"]
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        proc = self.proc
        for raw in iter(proc.stdout.readline, b""):
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            with self.lock:
                self.lines.append(line)
                if len(self.lines) > 6000:
                    self.lines = self.lines[-5000:]
        proc.wait()
        with self.lock:
            self.rc = proc.returncode
            self.ended = dt.datetime.now()
            secs = (self.ended - self.started).total_seconds()
            self.lines.append(f"[{self.ended:%H:%M:%S}] bitti ({'başarılı' if self.rc == 0 else f'hata kodu {self.rc}'}, "
                              f"{secs:.0f} sn)")
            try:
                OUT.mkdir(exist_ok=True)
                LOG_FILE.write_text("\n".join(self.lines), encoding="utf-8")
            except OSError:
                pass

    def stop(self) -> None:
        with self.lock:
            if self.running:
                self.proc.terminate()
                self.lines.append("— kullanıcı durdurdu —")

    def status(self, since: int = 0) -> dict:
        with self.lock:
            return {"calisiyor": self.running, "is": self.key, "baslik": self.title,
                    "basladi": self.started.strftime("%H:%M:%S") if self.started else None,
                    "bitti": self.ended.strftime("%H:%M:%S") if self.ended else None,
                    "rc": self.rc, "satir_sayisi": len(self.lines), "satirlar": self.lines[since:]}


JOB = Job()


# ====================================================================== veri dosyaları
def _settings():
    """settings.py'yi her seferinde yeniden okur (ayar değişiklikleri anında görünsün)."""
    import settings

    return importlib.reload(settings)


def durum() -> dict:
    from dibs_curve import __version__
    from dibs_curve.ayarlar import apply_overrides, describe
    from dibs_curve.universe import universe_source

    s = _settings()
    default = describe(s.CFG, s.LOOKBACK_DAYS)
    lookback = apply_overrides(s.CFG, s.LOOKBACK_DAYS)
    cur = describe(s.CFG, lookback)
    for c, d in zip(cur, default):
        c["default"] = d["value"]
    try:
        import blpapi  # noqa: F401

        bbg = True
    except Exception:
        bbg = False
    return {"surum": __version__, "python": sys.version.split()[0], "kok": str(ROOT), "blpapi": bbg,
            "evren": universe_source(), "ayarlar": cur, "is": JOB.status(10 ** 9), "isler": [
                {"key": k, "baslik": v[0], "aciklama": v[2]} for k, v in JOBS.items()],
            "ciktilar": outputs()}


def outputs() -> list:
    rows = []
    for folder, prefix in ((OUT, ""), (OUT_SYN, "sentetik/")):
        if not folder.exists():
            continue
        for f in folder.iterdir():
            if f.is_file() and f.suffix.lower() in (".xlsx", ".png", ".log", ".json", ".csv"):
                st = f.stat()
                rows.append({"ad": prefix + f.name, "boyut_kb": round(st.st_size / 1024, 1),
                             "zaman": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
    return sorted(rows, key=lambda r: r["zaman"], reverse=True)


def ozet() -> dict:
    real = OUT / "panel_ozet.json"
    syn = OUT_SYN / "panel_ozet_SENTETIK.json"
    for p, folder in ((real, ""), (syn, "sentetik/")):
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            d["klasor"] = folder
            return d
    return {}


def kagitlar() -> dict:
    from dibs_curve.universe import BOND_FILE, UNIVERSE_FILE, read_universe_csv

    info = {}
    oz = ozet()
    if oz.get("fiyat"):
        c = oz["fiyat"]["columns"]
        for r in oz["fiyat"]["rows"]:
            d = dict(zip(c, r))
            info[str(d.get("kimlik") or d.get("isin"))] = {
                "isin": d.get("isin"), "kaynak": d.get("kaynak"), "fiyat": d.get("fiyat"),
                "fiyat_tarihi": d.get("fiyat_tarihi"), "neden": d.get("neden")}
    if oz.get("seriler"):
        c = oz["seriler"]["columns"]
        for r in oz["seriler"]["rows"]:
            d = dict(zip(c, r))
            k = str(d.get("kimlik") or d.get("isin"))
            info.setdefault(k, {}).update({"isin": d.get("isin"), "ad": d.get("ad"), "vade": d.get("vade"),
                                           "sinyal": d.get("sinyal")})
    if BOND_FILE.exists():
        from openpyxl import load_workbook

        wb = load_workbook(BOND_FILE, data_only=True)
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        head = [str(h) if h is not None else "" for h in (rows[0] if rows else ["ID"])]
        body = [[_cell(v) for v in r] for r in rows[1:] if any(v not in (None, "") for v in r)]
        return {"kaynak": BOND_FILE.name, "basliklar": head, "satirlar": body, "bilgi": info}
    ids = read_universe_csv(UNIVERSE_FILE) if UNIVERSE_FILE.exists() else []
    return {"kaynak": BOND_FILE.name, "yeni": True, "basliklar": ["ID"], "satirlar": [[i] for i in ids],
            "bilgi": info}


def _cell(v):
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()[:10]
    return v


def kagitlar_kaydet(data: dict) -> str:
    from openpyxl import Workbook, load_workbook

    from dibs_curve.universe import BOND_FILE, _clean_id

    head = [str(h) for h in (data.get("basliklar") or ["ID"])] or ["ID"]
    rows = [r for r in (data.get("satirlar") or []) if r and str(r[0] or "").strip()]
    seen, clean = set(), []
    for r in rows:
        r = list(r) + [None] * (len(head) - len(r))
        r[0] = _clean_id(r[0])  # "YN434207 Corp" / "YN434207@BGN Corp" -> YN434207
        if r[0] in seen:
            continue
        seen.add(r[0])
        clean.append([None if (v == "" or v is None) else v for v in r[:len(head)]])
    try:
        if BOND_FILE.exists():
            shutil.copy2(BOND_FILE, BOND_FILE.with_name("BOND.yedek.xlsx"))
            wb = load_workbook(BOND_FILE)
            ws = wb.worksheets[0]
            if ws.max_row > 1:
                ws.delete_rows(2, ws.max_row)
            for j, h in enumerate(head, 1):
                if ws.cell(1, j).value in (None, ""):
                    ws.cell(1, j, h)
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "BOND"
            for j, h in enumerate(head, 1):
                ws.cell(1, j, h)
        for i, r in enumerate(clean, 2):
            for j, v in enumerate(r, 1):
                ws.cell(i, j, v)
        wb.save(BOND_FILE)
    except PermissionError:
        raise RuntimeError("BOND.xlsx kaydedilemedi — Excel'de açıksa kapatıp tekrar deneyin.")
    return f"{len(clean)} kâğıt kaydedildi (yedek: BOND.yedek.xlsx)"


def _read_csv(path: Path, cols: list) -> tuple:
    """(yorum satırları, kayıtlar)"""
    if not path.exists():
        return [], []
    text = path.read_text(encoding="utf-8-sig")
    comments = [l for l in text.splitlines() if l.lstrip().startswith("#")]
    body = "\n".join(l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#"))
    rows = []
    for r in csv.DictReader(io.StringIO(body)):
        rows.append({c: (r.get(c) or "").strip() for c in cols})
    return comments, rows


def _write_csv(path: Path, cols: list, rows: list, comments: list) -> None:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for c in comments:
        buf.write(c.rstrip("\n") + "\n")
    for r in rows:
        w.writerow([("" if r.get(c) is None else str(r.get(c)).strip()) for c in cols])
    path.write_text(buf.getvalue(), encoding="utf-8")


def olaylar() -> dict:
    _, rows = _read_csv(ROOT / "events.csv", EVENT_COLS)
    return {"satirlar": rows, "turler": EVENT_TYPES}


def olaylar_kaydet(data: dict) -> str:
    rows = []
    for r in data.get("satirlar") or []:
        if not str(r.get("date") or "").strip():
            continue
        dt.date.fromisoformat(str(r["date"])[:10])
        if r.get("type") not in EVENT_TYPES:
            raise ValueError(f"Bilinmeyen olay türü: {r.get('type')}")
        for k in ("amount_mn", "yield_pct"):
            if str(r.get(k) or "").strip():
                try:
                    r[k] = repr(parse_number(r[k]))
                except ValueError:
                    raise ValueError(f"{r['date']}: '{r[k]}' sayı olarak okunamadı ({k})")
        rows.append(r)
    rows.sort(key=lambda r: r["date"])
    comments, _ = _read_csv(ROOT / "events.csv", EVENT_COLS)
    _write_csv(ROOT / "events.csv", EVENT_COLS, rows, comments)
    return f"{len(rows)} olay kaydedildi"


def senaryolar() -> dict:
    _, rows = _read_csv(ROOT / "ppk_scenarios.csv", SCN_COLS)
    return {"satirlar": rows}


def senaryolar_kaydet(data: dict) -> str:
    rows = []
    for r in data.get("satirlar") or []:
        if not str(r.get("ppk_date") or "").strip():
            continue
        dt.date.fromisoformat(str(r["ppk_date"])[:10])
        try:
            r["change_bp"] = repr(parse_number(r.get("change_bp")))
        except ValueError:
            raise ValueError(f"{r['ppk_date']}: değişim '{r.get('change_bp')}' sayı olarak okunamadı")
        if str(r.get("prob") or "").strip():
            p = parse_number(r["prob"])
            if p > 1 and p <= 100:  # %25 yazıldıysa
                p = p / 100.0
            if not 0 <= p <= 1:
                raise ValueError("Olasılık 0 ile 1 arasında olmalı")
            r["prob"] = str(p)
        rows.append(r)
    comments, _ = _read_csv(ROOT / "ppk_scenarios.csv", SCN_COLS)
    _write_csv(ROOT / "ppk_scenarios.csv", SCN_COLS, rows, comments)
    return f"{len(rows)} senaryo satırı kaydedildi"


def fonlama(q: dict) -> dict:
    """Fonlama/taşıma analizi: son çalıştırmanın girdileriyle, panelde girilen spread ve ufukla anında."""
    from dibs_curve import tasima as TS
    from dibs_curve.panel_ozet import table

    oz = ozet()
    inp = oz.get("tasima_girdi")
    if not inp:
        raise RuntimeError("Fonlama analizi için modeli bir kez çalıştırın (Çalıştır > eğri) — bu sonuç eski sürümden.")

    def num(k, default=None):
        v = (q.get(k) or [None])[0]
        if v in (None, ""):
            return default
        return parse_number(v)

    base = (q.get("taban") or ["tlref"])[0]
    model = (q.get("model") or [None])[0] or None
    summary, df = TS.analyze(inp, num("spread"), int(num("ufuk", inp["varsayılan"]["ufuk_gun"])), base,
                             num("oran"), tahmin=oz.get("tahmin"), model=model)
    from dibs_curve.portfoy import clean

    return {"ozet": clean(summary), "tablo": table(df), "klasor": oz.get("klasor", "")}


def portfoy(q: dict) -> dict:
    """Portföy: kayıtlı satırlar + (son çalıştırma varsa) analiz, paneldeki fonlama/ufuk/model ile."""
    from dibs_curve import portfoy as PF

    rows = PF.load()
    out = {"satirlar": rows, "dosya": PF.FILE.name, "analiz": None}
    oz = ozet()
    inp = oz.get("tasima_girdi")
    if not inp:
        out["uyari"] = "Analiz için modeli bir kez çalıştırın (Çalıştır > eğri)."
        return PF.clean(out)
    out["isinler"] = [{"isin": s["isin"], "ad": s.get("ad"), "vade": s.get("vade"), "kimlik": s.get("kimlik")}
                      for s in inp["seriler"]]
    if not rows:
        return PF.clean(out)

    def num(k, default=None):
        v = (q.get(k) or [None])[0]
        if v in (None, ""):
            return default
        return parse_number(v)

    s = _settings()
    from dibs_curve.ayarlar import apply_overrides

    apply_overrides(s.CFG, s.LOOKBACK_DAYS)
    out["analiz"] = PF.analyze(rows, inp, oz.get("tahmin"), s.CFG, num("spread"),
                               int(num("ufuk", inp["varsayılan"]["ufuk_gun"])), (q.get("taban") or ["tlref"])[0],
                               num("oran"), (q.get("model") or [None])[0] or None)
    out["tarih"] = (oz.get("tahmin") or {}).get("tarih") or inp.get("fiyat_günü")
    return PF.clean(out)


def portfoy_kaydet(data: dict) -> str:
    from dibs_curve import portfoy as PF

    rows = PF.save(data.get("satirlar") or [])
    tot = sum(r["nominal"] for r in rows)
    return f"{len(rows)} satır kaydedildi (portfoy.csv), toplam nominal {tot:,.0f} TL".replace(",", ".")


def takvim() -> dict:
    from dibs_curve import takvim as T

    s = _settings()
    from dibs_curve.ayarlar import apply_overrides

    apply_overrides(s.CFG, s.LOOKBACK_DAYS)
    return {"simdi": T.date_process(dt.datetime.now(), s.CFG, T.get_calendar()), "satirlar": T.read_rows(),
            "dosya": T.FILE.exists(), "son_calisma": ozet().get("tarih")}


def takvim_kaydet(data: dict) -> str:
    from dibs_curve import takvim as T

    rows = T.write_rows(data.get("satirlar") or [])
    return f"{len(rows)} tatil günü kaydedildi (tatiller.csv)"


def ayarlar_kaydet(data: dict) -> str:
    from dibs_curve.ayarlar import FILE, LABELS, load, merge_and_save

    reset = list(data.get("sifirla") or [])
    clean, changed, dropped = merge_and_save(load(), data.get("degerler") or {}, reset, FILE)

    def show(v):
        return ", ".join(map(str, v)) if isinstance(v, list) else str(v).replace(".", ",") if isinstance(v, float) else str(v)

    parts = [f"{LABELS.get(k, k)} = {show(v)}" for k, v in changed.items()]
    parts += [f"{LABELS.get(k, k)} varsayılana döndü" for k in reset]
    msg = ("Kaydedildi: " + "; ".join(parts)) if parts else "Değişiklik yok"
    if dropped:
        msg += f" (eski geçersiz ayar atıldı: {', '.join(LABELS.get(k, k) for k in dropped)})"
    return msg + ". Bir sonraki çalıştırmada geçerli."


# ====================================================================== HTTP
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".png": "image/png", ".json": "application/json; charset=utf-8",
         ".svg": "image/svg+xml", ".log": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
         ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "DIBSPanel"

    def log_message(self, fmt, *args):  # konsolu sessiz tut
        pass

    # ---------------------------------------------------------------- yardımcılar
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        # NaN/Infinity geçerli JSON değil: tarayıcı tüm yanıtı reddeder (sayfa boş kalır) → null
        self._send(code, json.dumps(_json_safe(obj), ensure_ascii=False, default=str, allow_nan=False).encode("utf-8"),
                   TYPES[".json"])

    def _file(self, path: Path, download: bool = False):
        if not path.exists() or not path.is_file():
            return self._json({"hata": "dosya yok"}, 404)
        extra = {"Content-Disposition": f'attachment; filename="{path.name}"'} if download else None
        self._send(200, path.read_bytes(), TYPES.get(path.suffix.lower(), "application/octet-stream"), extra)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    # ---------------------------------------------------------------- GET
    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        q = parse_qs(u.query)
        try:
            if p in ("/", "/index.html"):
                return self._file(STATIC / "index.html")
            if p.startswith("/panel/"):
                f = (STATIC / p[len("/panel/"):]).resolve()
                if STATIC.resolve() not in f.parents:
                    return self._json({"hata": "yasak"}, 403)
                return self._file(f)
            if p.startswith("/cikti/"):
                name = p[len("/cikti/"):]
                base = OUT_SYN if name.startswith("sentetik/") else OUT
                name = name[len("sentetik/"):] if name.startswith("sentetik/") else name
                f = (base / name).resolve()
                if base.resolve() not in f.parents:
                    return self._json({"hata": "yasak"}, 403)
                return self._file(f, download="indir" in q)
            if p == "/api/eurusd/canli":
                return self._json(LIVE.status())
            if p == "/api/eurusd":
                return self._json(eurusd_ozet())
            if p == "/eurusd/pnl.html":
                return self._file(EUR_OUT / "pnl.html")
            if p == "/api/durum":
                return self._json(durum())
            if p == "/api/ozet":
                return self._json(ozet())
            if p == "/api/kagitlar":
                return self._json(kagitlar())
            if p == "/api/olaylar":
                return self._json(olaylar())
            if p == "/api/senaryolar":
                return self._json(senaryolar())
            if p == "/api/fonlama":
                return self._json(fonlama(q))
            if p == "/api/takvim":
                return self._json(takvim())
            if p == "/api/portfoy":
                return self._json(portfoy(q))
            if p == "/api/is":
                return self._json(JOB.status(int((q.get("from") or ["0"])[0])))
            return self._json({"hata": "bulunamadı"}, 404)
        except Exception as e:
            return self._json({"hata": f"{type(e).__name__}: {e}"}, 500)

    # ---------------------------------------------------------------- POST
    def do_POST(self):
        # başka sitelerin tarayıcı üzerinden istek atmasını engelle (özel başlık = CORS ön kontrolü gerekir)
        if self.headers.get("X-Panel") != "1":
            return self._json({"hata": "yasak"}, 403)
        p = urlparse(self.path).path
        try:
            data = self._body()
            if p == "/api/eurusd/canli/basla":
                try:
                    LIVE.start(data.get("kaynak") or "blpapi")
                except RuntimeError as e:
                    return self._json({"hata": str(e)}, 400)
                return self._json({"mesaj": "Canlı sanal trade başladı; P&L sıfırdan sayılıyor."})
            if p == "/api/eurusd/canli/durdur":
                LIVE.stop()
                return self._json({"mesaj": "Canlı sanal trade durduruldu."})
            if p == "/api/calistir":
                key = data.get("is")
                if key not in JOBS:
                    return self._json({"hata": "bilinmeyen iş"}, 400)
                JOB.start(key)
                return self._json({"mesaj": f"{JOBS[key][0]} başladı"})
            if p == "/api/durdur":
                JOB.stop()
                return self._json({"mesaj": "durduruldu"})
            if p == "/api/ayarlar":
                return self._json({"mesaj": ayarlar_kaydet(data)})
            if p == "/api/kagitlar":
                return self._json({"mesaj": kagitlar_kaydet(data)})
            if p == "/api/olaylar":
                return self._json({"mesaj": olaylar_kaydet(data)})
            if p == "/api/senaryolar":
                return self._json({"mesaj": senaryolar_kaydet(data)})
            if p == "/api/takvim":
                return self._json({"mesaj": takvim_kaydet(data)})
            if p == "/api/portfoy":
                return self._json({"mesaj": portfoy_kaydet(data)})
            return self._json({"hata": "bulunamadı"}, 404)
        except (ValueError, RuntimeError) as e:
            return self._json({"hata": str(e)}, 400)
        except Exception as e:
            return self._json({"hata": f"{type(e).__name__}: {e}"}, 500)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description="DİBS eğri paneli")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--acma", action="store_true", help="tarayıcıyı açma")
    a = ap.parse_args()
    srv = None
    for port in range(a.port, a.port + 20):
        try:
            srv = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        print("Boş port bulunamadı.")
        return 1
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print("=" * 64)
    print(" DİBS eğri paneli çalışıyor:", url)
    print(" Tarayıcı açılmazsa bu adresi kopyalayın. Kapatmak için bu pencereyi kapatın.")
    print("=" * 64)
    if not a.acma:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        JOB.stop()
        LIVE.stop()
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
