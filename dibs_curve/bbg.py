"""Bloomberg Desktop/Server API (blpapi) için ince bir sarmalayıcı.

Gereken: Bloomberg Terminal açık ve oturum açılmış bir makine + `pip install blpapi`
(blpapi kurulumu: Bloomberg'in kendi paket deposundan, bkz. README).

Çıktılar, CSV yükleyicilerle aynı şemadadır; böylece model tarafı veri
kaynağından bağımsızdır:
  static : isin, name, coupon, freq, maturity, issue_date, kind, amt_out
  quotes : date, isin, bid, ask, last, volume
  anchor : date, rate   (yüzde, gecelik basit faiz)
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .config import Config

STATIC_FIELDS = [
    "NAME", "ID_ISIN", "CPN", "CPN_FREQ", "CPN_TYP", "MATURITY", "ISSUE_DT",
    "AMT_OUTSTANDING", "INFLATION_LINKED_INDICATOR", "FLOATER", "SECURITY_TYP",
]
QUOTE_FIELDS = ["PX_BID", "PX_ASK", "PX_LAST", "PX_VOLUME"]


class BloombergClient:
    def __init__(self, host: str = "localhost", port: int = 8194, timeout_ms: int = 30000):
        try:
            import blpapi  # noqa: F401
        except ImportError as e:  # pragma: no cover
            raise ImportError(
                "blpapi bulunamadı. Kurulum: pip install --index-url="
                "https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi"
            ) from e
        import blpapi

        self.blpapi = blpapi
        self.timeout_ms = timeout_ms
        opts = blpapi.SessionOptions()
        opts.setServerHost(host)
        opts.setServerPort(port)
        self.session = blpapi.Session(opts)
        if not self.session.start():
            raise RuntimeError("Bloomberg oturumu başlatılamadı (Terminal açık ve giriş yapılmış mı?)")
        if not self.session.openService("//blp/refdata"):
            raise RuntimeError("//blp/refdata servisi açılamadı")
        self.svc = self.session.getService("//blp/refdata")

    def close(self):
        try:
            self.session.stop()
        except Exception:
            pass

    # ------------------------------------------------------------------ yardımcılar
    @staticmethod
    def _set_overrides(req, overrides: dict | None):
        if not overrides:
            return
        ovs = req.getElement("overrides")
        for k, v in overrides.items():
            o = ovs.appendElement()
            o.setElement("fieldId", k)
            o.setElement("value", str(v))

    def _run(self, req, handler):
        self.session.sendRequest(req)
        while True:
            ev = self.session.nextEvent(self.timeout_ms)
            et = ev.eventType()
            for msg in ev:
                handler(msg)
            if et == self.blpapi.Event.RESPONSE:
                break
            if et == self.blpapi.Event.TIMEOUT:
                raise TimeoutError("Bloomberg yanıtı zaman aşımına uğradı")

    @staticmethod
    def _el_value(el):
        if el.isArray():  # bulk alan
            rows = []
            for j in range(el.numValues()):
                seq = el.getValueAsElement(j)
                rows.append({str(seq.getElement(k).name()): seq.getElement(k).getValue()
                             for k in range(seq.numElements())})
            return rows
        return el.getValue()

    # ------------------------------------------------------------------ istekler
    def ref(self, securities: list[str], fields: list[str], overrides: dict | None = None) -> pd.DataFrame:
        """BDP karşılığı. Satır = menkul kıymet."""
        req = self.svc.createRequest("ReferenceDataRequest")
        for s in securities:
            req.getElement("securities").appendValue(s)
        for f in fields:
            req.getElement("fields").appendValue(f)
        self._set_overrides(req, overrides)
        rows = []

        def handler(msg):
            if not msg.hasElement("securityData"):
                return
            arr = msg.getElement("securityData")
            for i in range(arr.numValues()):
                sd = arr.getValueAsElement(i)
                row = {"security": sd.getElementAsString("security")}
                if sd.hasElement("securityError"):
                    row["error"] = sd.getElement("securityError").getElementAsString("message")
                else:
                    fd = sd.getElement("fieldData")
                    for f in fields:
                        if fd.hasElement(f):
                            row[f] = self._el_value(fd.getElement(f))
                rows.append(row)

        self._run(req, handler)
        return pd.DataFrame(rows)

    def hist(self, securities: list[str], fields: list[str], start, end,
             overrides: dict | None = None) -> pd.DataFrame:
        """BDH karşılığı. Uzun format: date, security, <alanlar>."""
        req = self.svc.createRequest("HistoricalDataRequest")
        for s in securities:
            req.getElement("securities").appendValue(s)
        for f in fields:
            req.getElement("fields").appendValue(f)
        req.set("startDate", pd.Timestamp(start).strftime("%Y%m%d"))
        req.set("endDate", pd.Timestamp(end).strftime("%Y%m%d"))
        req.set("periodicitySelection", "DAILY")
        req.set("nonTradingDayFillOption", "ACTIVE_DAYS_ONLY")
        self._set_overrides(req, overrides)
        rows = []

        def handler(msg):
            if not msg.hasElement("securityData"):
                return
            sd = msg.getElement("securityData")
            sec = sd.getElementAsString("security")
            if sd.hasElement("securityError"):
                return
            fda = sd.getElement("fieldData")
            for i in range(fda.numValues()):
                r = fda.getValueAsElement(i)
                row = {"security": sec, "date": pd.Timestamp(r.getElementAsDatetime("date"))}
                for f in fields:
                    if r.hasElement(f):
                        row[f] = r.getElement(f).getValue()
                rows.append(row)

        self._run(req, handler)
        return pd.DataFrame(rows)


# ====================================================================== şemaya çevirme
def _classify(row: pd.Series) -> str:
    def s(x):
        return "" if x is None or (isinstance(x, float) and np.isnan(x)) else str(x).upper()

    if s(row.get("INFLATION_LINKED_INDICATOR")) == "Y":
        return "CPI"
    cpn_typ = s(row.get("CPN_TYP"))
    if s(row.get("FLOATER")) == "Y" or "FLOAT" in cpn_typ or "VARIABLE" in cpn_typ:
        return "FLOAT"
    cpn = row.get("CPN")
    if "ZERO" in cpn_typ or "DISCOUNT" in cpn_typ or (cpn is not None and float(cpn or 0) == 0.0):
        return "ZERO"
    if "FIXED" in cpn_typ or cpn_typ == "":
        return "FIXED"
    return "OTHER"


def fetch_static(client: BloombergClient, isins: list[str], cfg: Config) -> pd.DataFrame:
    secs = [cfg.sec_id(i) for i in isins]
    raw = client.ref(secs, STATIC_FIELDS)
    raw["isin"] = raw["security"].map(dict(zip(secs, isins)))
    if "error" in raw:
        bad = raw[raw["error"].notna()]
        if len(bad):
            print("UYARI — Bloomberg'in tanımadığı kimlikler:\n", bad[["security", "error"]])
        raw = raw[raw["error"].isna()]
    out = pd.DataFrame({
        "isin": raw["isin"],
        "name": raw.get("NAME"),
        "coupon": pd.to_numeric(raw.get("CPN"), errors="coerce").fillna(0.0),
        "freq": pd.to_numeric(raw.get("CPN_FREQ"), errors="coerce").fillna(0).astype(int),
        "maturity": pd.to_datetime(raw.get("MATURITY")),
        "issue_date": pd.to_datetime(raw.get("ISSUE_DT")),
        "kind": raw.apply(_classify, axis=1),
        "amt_out": pd.to_numeric(raw.get("AMT_OUTSTANDING"), errors="coerce"),
    })
    return out.reset_index(drop=True)


def fetch_quotes_history(client: BloombergClient, isins: list[str], start, end, cfg: Config) -> pd.DataFrame:
    secs = [cfg.sec_id(i) for i in isins]
    raw = client.hist(secs, QUOTE_FIELDS, start, end)
    if raw.empty:
        return pd.DataFrame(columns=["date", "isin", "bid", "ask", "last", "volume"])
    raw["isin"] = raw["security"].map(dict(zip(secs, isins)))
    return pd.DataFrame({
        "date": pd.to_datetime(raw["date"]).dt.normalize(),
        "isin": raw["isin"],
        "bid": pd.to_numeric(raw.get("PX_BID"), errors="coerce"),
        "ask": pd.to_numeric(raw.get("PX_ASK"), errors="coerce"),
        "last": pd.to_numeric(raw.get("PX_LAST"), errors="coerce"),
        "volume": pd.to_numeric(raw.get("PX_VOLUME"), errors="coerce"),
    })


def fetch_quotes_live(client: BloombergClient, isins: list[str], cfg: Config,
                      date: dt.date | None = None) -> pd.DataFrame:
    """Gün içi anlık kotasyonlar (BDP). Bugünün satırı olarak döner."""
    secs = [cfg.sec_id(i) for i in isins]
    raw = client.ref(secs, QUOTE_FIELDS)
    raw["isin"] = raw["security"].map(dict(zip(secs, isins)))
    d = pd.Timestamp(date or dt.date.today()).normalize()
    return pd.DataFrame({
        "date": d,
        "isin": raw["isin"],
        "bid": pd.to_numeric(raw.get("PX_BID"), errors="coerce"),
        "ask": pd.to_numeric(raw.get("PX_ASK"), errors="coerce"),
        "last": pd.to_numeric(raw.get("PX_LAST"), errors="coerce"),
        "volume": pd.to_numeric(raw.get("PX_VOLUME"), errors="coerce"),
    })


def fetch_anchor_history(client: BloombergClient, start, end, cfg: Config) -> pd.DataFrame:
    if not cfg.anchor_ticker:
        return pd.DataFrame(columns=["date", "rate"])
    raw = client.hist([cfg.anchor_ticker], [cfg.anchor_field], start, end)
    if raw.empty:
        return pd.DataFrame(columns=["date", "rate"])
    return pd.DataFrame({"date": pd.to_datetime(raw["date"]).dt.normalize(),
                         "rate": pd.to_numeric(raw[cfg.anchor_field], errors="coerce")})
