"""Bloomberg bağlantısı: geçmiş veri çekme, canlı kotasyon kaynakları ve Excel şablonu.

Üç yol var, hangisi kolaysa:
  1. Excel (önerilen başlangıç): `python main.py excel-template` → bloomberg/EURUSD_bloomberg_sablon.xlsx.
     Geçmiş için BDH sayfalarını doldurup değer olarak kaydet, data/raw/ içine koy.
     Canlı için "Canli" sayfasındaki BDP hücrelerini xlwings ile saniyede bir okuruz (`--source excel`).
  2. Python Bloomberg API (blpapi), Terminal açık makinede: `python main.py fetch --days 120`
     (1 dk bid/ask barları) ve `python main.py live --source blpapi` (abonelik, gerçek tick).
  3. CSV: herhangi bir kaynaktan VERI_FORMATI.md formatında dosya.

Hiçbiri emir göndermez; sadece fiyat okur.
"""
from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Iterator

import pandas as pd

# Ek veriler: (kolon adı, Bloomberg ticker). Model bunları "makro" özelliğinde kullanır; yoksa sorun değil.
EXTRAS = {
    "dxy": "DXY Index",          # dolar endeksi
    "us2y": "USGG2YR Index",     # ABD 2 yıllık getiri
    "de2y": "GDBR2 Index",       # Almanya 2 yıllık getiri
    "vol1m": "EURUSDV1M Curncy",  # 1 aylık ATM opsiyon volatilitesi
}
LIVE_FIELDS = ["BID", "ASK", "LAST_PRICE", "BID_SIZE", "ASK_SIZE"]


def _blpapi():
    try:
        import blpapi  # type: ignore
        return blpapi
    except ImportError as e:  # pragma: no cover
        raise ImportError("blpapi yok. Kurulum: pip install --index-url="
                          "https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi") from e


def _session(service: str, host="localhost", port=8194):
    blpapi = _blpapi()
    opts = blpapi.SessionOptions()
    opts.setServerHost(host)
    opts.setServerPort(port)
    s = blpapi.Session(opts)
    if not s.start() or not s.openService(service):
        raise RuntimeError(f"Bloomberg oturumu/servisi açılamadı ({service}). Terminal açık ve giriş yapılmış mı?")
    return s


# ---------------------------------------------------------------- geçmiş veri (blpapi)
def intraday_bars(session, ticker: str, event: str, start: dt.datetime, end: dt.datetime,
                  interval: int = 1) -> pd.Series:
    """1 dk bar kapanışları (UTC). event: BID, ASK veya TRADE."""
    blpapi = _blpapi()
    svc = session.getService("//blp/refdata")
    req = svc.createRequest("IntradayBarRequest")
    req.set("security", ticker)
    req.set("eventType", event)
    req.set("interval", interval)
    req.set("startDateTime", start)
    req.set("endDateTime", end)
    session.sendRequest(req)
    rows = []
    while True:
        ev = session.nextEvent(60000)
        for msg in ev:
            if msg.hasElement("responseError"):
                raise RuntimeError(f"{ticker} {event}: {msg.getElement('responseError')}")
            if msg.hasElement("barData"):
                arr = msg.getElement("barData").getElement("barTickData")
                for i in range(arr.numValues()):
                    b = arr.getValueAsElement(i)
                    rows.append((b.getElementAsDatetime("time"), b.getElementAsFloat("close")))
        if ev.eventType() == blpapi.Event.RESPONSE:
            break
        if ev.eventType() == blpapi.Event.TIMEOUT:
            raise TimeoutError("Bloomberg yanıtı zaman aşımı")
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series([r[1] for r in rows], index=pd.to_datetime([r[0] for r in rows]))
    # bar zamanı açılış dakikasıdır; kapanış fiyatını bar sonuna taşı
    s.index = (s.index.tz_localize("UTC") if s.index.tz is None else s.index.tz_convert("UTC")) + pd.Timedelta(minutes=interval)
    return s


def _last_saved(out: Path) -> dt.datetime | None:
    """Daha önce kaydedilmiş dosyalardaki en son zaman (UTC, tz'siz)."""
    files = sorted(out.glob("EURUSD_bbg_*.csv"))
    if not files:
        return None
    ts = pd.read_csv(files[-1], usecols=["timestamp_utc"])["timestamp_utc"]
    return pd.to_datetime(ts).max().to_pydatetime() if len(ts) else None


def _merge_write(path: Path, df: pd.DataFrame) -> int:
    """Haftalık dosyaya ekler: eski satırlar korunur, çakışan zamanlarda yeni veri kazanır."""
    df = df.copy()
    df.index = df.index.strftime("%Y-%m-%d %H:%M:%S")
    df.index.name = "timestamp_utc"
    if path.exists():
        old = pd.read_csv(path, index_col="timestamp_utc")
        df = pd.concat([old, df])
        df = df[~df.index.duplicated(keep="last")].sort_index()
    df.to_csv(path)
    return len(df)


def fetch_history(out_dir: str, days: int = 120, ticker: str = "EURUSD Curncy", extras: bool = True,
                  full: bool = False, log=print) -> list[str]:
    """1 dk bid/ask (+ ek veriler) barlarını haftalık CSV'lere yazar (yerel veri deposu).

    Artımlıdır: daha önce çekilmiş veri tekrar çekilmez. Klasörde dosya varsa sadece
    en son kaydedilen andan bugüne kadar olan kısım istenir ve ilgili haftanın
    dosyasına eklenir. `full=True` son `days` günü baştan çeker (eski dosyalar
    silinmez, üzerine birleştirilir). Bloomberg 1 dk geçmişi ~140 iş günüyle sınırlı
    olduğu için düzenli çekmek, zamanla bu sınırdan uzun bir arşiv biriktirir.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    end = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    start = end - dt.timedelta(days=days)
    last = None if full else _last_saved(out)
    if last is not None:
        if last >= end - dt.timedelta(minutes=1):
            log("Veri deposu güncel, Bloomberg'e istek gönderilmedi.")
            return []
        start = max(start, last - dt.timedelta(minutes=5))   # küçük örtüşme: son bar kesin tamamlansın
        log(f"Depoda {last:%Y-%m-%d %H:%M} UTC'ye kadar veri var; sadece sonrası çekiliyor.")

    s = _session("//blp/refdata")
    paths = []
    try:
        cur = start
        while cur < end:   # hafta sınırlarında böl: her dosya bir hafta (pazartesi 00:00 UTC'den)
            monday = (cur - dt.timedelta(days=cur.weekday())).replace(hour=0, minute=0)
            nxt = min(monday + dt.timedelta(days=7), end)
            bid = intraday_bars(s, ticker, "BID", cur, nxt)
            ask = intraday_bars(s, ticker, "ASK", cur, nxt)
            if len(bid) and len(ask):
                df = pd.DataFrame({"bid": bid, "ask": ask}).dropna()
                try:
                    lastpx = intraday_bars(s, ticker, "TRADE", cur, nxt)
                    if len(lastpx):
                        df["last"] = lastpx.reindex(df.index)
                except Exception:
                    pass
                if extras:
                    for col, tk in EXTRAS.items():
                        try:
                            x = intraday_bars(s, tk, "TRADE", cur, nxt)
                            if len(x):
                                df[col] = x.reindex(df.index, method="ffill")
                        except Exception as e:
                            log(f"  [uyarı] {tk}: {e}")
                p = out / f"EURUSD_bbg_{monday:%Y%m%d}.csv"
                n = _merge_write(p, df)
                paths.append(str(p))
                log(f"  {p.name}: +{len(df):,} satır (dosyada {n:,})")
            cur = nxt
    finally:
        s.stop()
    return paths


# ---------------------------------------------------------------- canlı kaynaklar
def _num(v):
    """Excel/Bloomberg hücre değeri → float. '1,0716' gibi Türkçe ondalığı da okur;
    '#N/A Requesting Data...' gibi metinler None döner."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    try:
        return float(str(v).strip().replace(" ", "").replace(",", "."))
    except ValueError:
        return None


_ALIAS = {"bid": "bid", "px_bid": "bid", "ask": "ask", "px_ask": "ask",
          "last": "last", "last_price": "last", "px_last": "last", "mid": "mid", "px_mid": "mid",
          "bid_size": "bid_size", "ask_size": "ask_size"}


def complete_quote(q: dict, pip: float = 1e-4) -> dict | None:
    """bid/ask yoksa PX_LAST (ya da mid) etrafında 1 pip spread varsayar. Fiyat hiç yoksa None."""
    q = dict(q)
    bid, ask = q.get("bid"), q.get("ask")
    if bid and ask and ask > bid > 0:
        return q
    ref = q.get("last") or q.get("mid") or ((bid + ask) / 2 if bid and ask else None) or bid or ask
    if not ref or ref <= 0:
        return None
    q["bid"], q["ask"] = ref - pip / 2, ref + pip / 2
    q["tahmini_spread"] = 1.0
    return q


# Kaynaklar fiyat gelmese de en geç `heartbeat` saniyede bir (zaman, None) üretir:
# böylece dakika barı, yeni kotasyon beklemeden saatinde kapanır ve model sinyal üretir.
class BlpapiLive:
    """//blp/mktdata aboneliği (BID, ASK, LAST_PRICE / PX_LAST). Her güncellemede (ts, kotasyon) üretir."""

    FIELDS = ["BID", "ASK", "LAST_PRICE", "PX_LAST", "BID_SIZE", "ASK_SIZE"]

    def __init__(self, ticker: str = "EURUSD Curncy", log=print):
        self.ticker, self.log = ticker, log

    def __iter__(self) -> Iterator[tuple[pd.Timestamp, dict | None]]:
        blpapi = _blpapi()
        s = _session("//blp/mktdata")
        subs = blpapi.SubscriptionList()
        subs.add(self.ticker, self.FIELDS, "", blpapi.CorrelationId(self.ticker))
        s.subscribe(subs)
        q: dict = {}
        n = 0
        try:
            while True:
                ev = s.nextEvent(1000)
                et = ev.eventType()
                if et == blpapi.Event.SUBSCRIPTION_STATUS:
                    for msg in ev:
                        t = str(msg.messageType())
                        if t in ("SubscriptionFailure", "SubscriptionTerminated"):
                            self.log(f"[Bloomberg] {t}: {msg}")
                    yield pd.Timestamp.now(tz="UTC"), None
                    continue
                if et != blpapi.Event.SUBSCRIPTION_DATA:
                    yield pd.Timestamp.now(tz="UTC"), None     # zaman aşımı: kalp atışı
                    continue
                for msg in ev:
                    for f in self.FIELDS:
                        if msg.hasElement(f):
                            try:
                                v = msg.getElementAsFloat(f)
                            except Exception:
                                continue
                            if v == v and v != 0:
                                q[_ALIAS[f.lower()]] = v
                full = complete_quote(q)
                if full:
                    n += 1
                    if n == 1:
                        self.log(f"[Bloomberg] ilk kotasyon: {', '.join(f'{k}={v:g}' for k, v in q.items())}")
                    yield pd.Timestamp.now(tz="UTC"), full
                else:
                    yield pd.Timestamp.now(tz="UTC"), None
        finally:
            s.stop()


class ExcelLive:
    """Açık Excel'deki BDP hücrelerini okur (xlwings, Windows). Şablondaki 'Canli' sayfası: A=alan, B=değer.

    A sütunundaki ad bid/ask/last ya da Bloomberg alan adı (BID, ASK, PX_LAST, LAST_PRICE) olabilir.
    Değer değişmese de her okumada kotasyon üretir (fiyat sabitse bar yine kapanır); Excel meşgulse
    (hücre düzenleniyor vb.) hata vermez, bir sonraki saniye tekrar dener.
    """

    def __init__(self, book: str, sheet: str = "Canli", poll_seconds: float = 1.0, log=print):
        self.book, self.sheet, self.poll, self.log = book, sheet, poll_seconds, log

    def _sheet(self):
        import xlwings as xw  # pip install xlwings
        name = Path(self.book).name.lower() if self.book else ""
        found = []
        # önce açık Excel kitapları: adı eşleşen, yoksa içinde 'Canli' sayfası olan ilk kitap
        for app in xw.apps:
            for bk in app.books:
                if self.sheet in [x.name for x in bk.sheets]:
                    found.append(bk)
                    if bk.name.lower() == name:
                        return bk.sheets[self.sheet]
        if found:
            self.log(f"Excel: '{found[0].name}' kitabının '{self.sheet}' sayfası okunuyor")
            return found[0].sheets[self.sheet]
        p = Path(self.book)
        for cand in (p, Path(__file__).resolve().parent.parent / "bloomberg" / p.name,
                     Path(__file__).resolve().parent.parent / "bloomberg" / "EURUSD_bloomberg_sablon.xlsx"):
            if cand.exists():
                self.log(f"Excel: {cand} açılıyor")
                return xw.Book(str(cand)).sheets[self.sheet]
        raise RuntimeError(f"İçinde '{self.sheet}' sayfası olan açık bir Excel kitabı bulunamadı. "
                           "Bloomberg şablonunu (eurusd_algo/bloomberg/) Excel'de açıp tekrar başlatın.")

    def __iter__(self) -> Iterator[tuple[pd.Timestamp, dict | None]]:
        sh = self._sheet()
        errors, warned = 0, False
        while True:
            t0 = time.time()
            q = None
            try:
                vals = sh.range("A1:B20").value
                raw = {}
                for k, v in vals:
                    key = _ALIAS.get(str(k).strip().lower()) if k else None
                    if key is None and k:
                        key = str(k).strip().lower()
                    x = _num(v)
                    if key and x is not None:
                        raw[key] = x
                q = complete_quote(raw)
                if q is None and not warned:
                    self.log(f"[uyarı] Excel '{self.sheet}' sayfasında fiyat okunamadı (A=alan adı, B=değer; "
                             f"BID/ASK/PX_LAST bekleniyor). Okunan: {raw}")
                    warned = True
                errors = 0
            except Exception as e:   # Excel meşgul / kitap kapandı
                errors += 1
                if errors in (1, 30) or errors % 300 == 0:
                    self.log(f"[uyarı] Excel okunamadı ({errors}. deneme): {e}")
                if errors % 30 == 0:
                    try:
                        sh = self._sheet()
                    except Exception:
                        pass
            yield pd.Timestamp.now(tz="UTC"), q
            time.sleep(max(0.0, self.poll - (time.time() - t0)))


class CsvReplayLive:
    """Test / prova: tick CSV'sini canlıymış gibi oynatır (zamanı dosyadan alır)."""

    def __init__(self, ticks: pd.DataFrame, speed: float = 0.0):
        self.ticks, self.speed = ticks, speed

    def __iter__(self):
        prev = None
        cols = list(self.ticks.columns)
        for ts, *vals in self.ticks.itertuples():
            if self.speed and prev is not None:
                time.sleep(min((ts - prev).total_seconds() / self.speed, 2.0))
            prev = ts
            yield ts, dict(zip(cols, vals))


# ---------------------------------------------------------------- Excel şablonu
def make_excel_template(path: str, ticker: str = "EURUSD Curncy", days: int = 120) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Talimat"
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    lines = [
        "EURUSD algo – Bloomberg Excel şablonu",
        "",
        "AYARLAR (B12:B14) – geçmiş veri aralığı",
        "1) Bloomberg Terminal açık, Excel'de Bloomberg eklentisi yüklü olsun.",
        "2) Bid_1dk ve Ask_1dk sayfalarındaki BDH formülleri 1 dakikalık bid/ask kapanışlarını çeker (~140 iş günü geriye gider).",
        "   Formül hata verirse: Bloomberg sekmesi > Spreadsheet Builder / Import Data > Intraday Bars ile aynısını kur;",
        "   A kolonunda tarih-saat, B kolonunda kapanış kalsın, sayfa adı aynı kalsın.",
        "3) Veri gelince tüm sayfaları kopyala > değer olarak yapıştır, 'EURUSD_YYYYMMDD.xlsx' adıyla data/raw/ içine kaydet.",
        "4) DXY, US2Y, DE2Y, VOL1M sayfaları isteğe bağlı (model 'makro' özelliğinde kullanır). Çekemezsen sil.",
        "5) Canli sayfası: BDP ile anlık fiyat. Bu dosya açıkken `python main.py live --source excel` saniyede bir okur.",
        "",
        "Saat dilimi: BDH çıktısı Terminal saatindeyse config.json'da data.source_timezone = 'Europe/Istanbul' yap.",
    ]
    for i, t in enumerate(lines, 1):
        ws.cell(i, 1, t)
    ws["A1"].font = Font(bold=True, size=14)
    ws["A12"], ws["B12"] = "Ticker", ticker
    ws["A13"], ws["B13"] = "Başlangıç", f"{start:%Y-%m-%d} 00:00"
    ws["A14"], ws["B14"] = "Bitiş", f"{end:%Y-%m-%d} 00:00"
    ws.column_dimensions["A"].width = 120

    def bdh_sheet(name: str, sec: str, bar_type: str):
        sh = wb.create_sheet(name)
        sh["A1"], sh["B1"] = "Date", "Close"
        sec_ref = sec if sec.startswith("Talimat!") else f'"{sec}"'
        sh["A2"] = (f'=BDH({sec_ref},"LAST_PRICE",Talimat!$B$13,Talimat!$B$14,"BarTp={bar_type}","BarSz=1",'
                    f'"Dir=V","Dts=S","Sort=A","IntrRw=True","Fill=P","Days=A")')
        sh.column_dimensions["A"].width = 20

    bdh_sheet("Bid_1dk", "Talimat!$B$12", "B")
    bdh_sheet("Ask_1dk", "Talimat!$B$12", "A")
    bdh_sheet("Last_1dk", "Talimat!$B$12", "T")
    for col, tk in EXTRAS.items():
        bdh_sheet(col.upper(), tk, "T")

    lv = wb.create_sheet("Canli")
    lv["A1"], lv["B1"] = "Alan", "Değer"
    rows = [("bid", ticker, "BID"), ("ask", ticker, "ASK"), ("last", ticker, "LAST_PRICE"),
            ("bid_size", ticker, "BID_SIZE"), ("ask_size", ticker, "ASK_SIZE")]
    rows += [(col, tk, "PX_LAST") for col, tk in EXTRAS.items()]
    for i, (k, tk, fld) in enumerate(rows, 2):
        lv.cell(i, 1, k)
        lv.cell(i, 2, f'=BDP("{tk}","{fld}")')
    lv["D1"], lv["D2"] = "Güncelleme", "=NOW()"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
