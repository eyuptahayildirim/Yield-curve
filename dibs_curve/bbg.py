"""Bloomberg Desktop/Server API (blpapi) için ince bir sarmalayıcı.

Gereken: Bloomberg Terminal açık ve oturum açılmış bir makine + `pip install blpapi`
(blpapi kurulumu: Bloomberg'in kendi paket deposundan, bkz. README).

Çıktılar, CSV yükleyicilerle aynı şemadadır; böylece model tarafı veri
kaynağından bağımsızdır:
  static : isin, name, coupon, freq, maturity, issue_date, kind, amt_out
  quotes : date, isin, bid, ask, last, volume, source (fiyatın geldiği kaynak: ISL1/BGN/BVAL)
  anchor : date, rate   (yüzde, gecelik basit faiz)
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from .config import Config, fill_template

STATIC_FIELDS = [
    "NAME", "ID_ISIN", "CPN", "CPN_FREQ", "CPN_TYP", "MATURITY", "ISSUE_DT",
    "AMT_OUTSTANDING", "INFLATION_LINKED_INDICATOR", "FLOATER", "SECURITY_TYP", "CRNCY",
]
QUOTE_FIELDS = ["PX_BID", "PX_ASK", "PX_LAST", "PX_MID", "PX_VOLUME"]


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

    @staticmethod
    def _field_errors(sd) -> str | None:
        """Alan bazında Bloomberg hataları (ör. 'PX_LAST: Field not applicable to security',
        yetki/abonelik eksikliği). Yoksa None."""
        try:
            if not sd.hasElement("fieldExceptions"):
                return None
            fe = sd.getElement("fieldExceptions")
            msgs = []
            for j in range(fe.numValues()):
                e = fe.getValueAsElement(j)
                fid = e.getElementAsString("fieldId")
                info = e.getElement("errorInfo")
                msg = info.getElementAsString("message") if info.hasElement("message") else ""
                msgs.append(f"{fid}: {msg}")
            return "; ".join(msgs) or None
        except Exception:
            return None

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
                row["field_errors"] = self._field_errors(sd)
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


def _sources(cfg: Config) -> list:
    return cfg.sources() or [cfg.static_source]


def _num_col(raw: pd.DataFrame, col: str) -> pd.Series:
    """Sütun yoksa (Bloomberg o alanı hiç döndürmediyse) NaN serisi."""
    if col in raw.columns:
        return pd.to_numeric(raw[col], errors="coerce")
    return pd.Series(np.nan, index=raw.index, dtype=float)


def _date_col(raw: pd.DataFrame, col: str) -> pd.Series:
    if col in raw.columns:
        return pd.to_datetime(raw[col], errors="coerce")
    return pd.Series(pd.NaT, index=raw.index, dtype="datetime64[ns]")


# ====================================================================== kimlik formatı
# Bloomberg kimliği için denenecek formatlar ({pcs} = fiyat kaynağı)
TEMPLATE_CANDIDATES = ["{id}@{pcs} Corp", "{id}@{pcs} Govt", "/isin/{id}@{pcs}", "{id} {pcs} ISIN", "{id} {pcs} Corp",
                       "{id} {pcs} Govt"]
PLAIN_CANDIDATES = ["{id} Corp", "{id} Govt", "/isin/{id}"]


class IdentifierError(RuntimeError):
    """Hiçbir ISIN Bloomberg'de tanınmadı."""


def _recognized(client, secs: list) -> int:
    try:
        raw = client.ref(secs, ["NAME"])
    except Exception:
        return 0
    if raw.empty:
        return 0
    if "error" not in raw.columns:
        return len(raw)
    return int(raw["error"].apply(lambda e: not isinstance(e, str)).sum())


def resolve_template(client, isins: list, cfg: Config, n_probe: int = 5, verbose: bool = True) -> dict:
    """settings.py'deki kimlik formatı (sec_template) Bloomberg'de çalışıyor mu? Çalışmıyorsa
    bilinen formatları dener; çalışanı bulursa bu çalışma için cfg.sec_template'e yazar.

    Döner: {"template": kullanılan format ya da None, "changed": bool, "configured": ayardaki,
            "plain_ok": fiyat kaynaksız kimlik çalışıyor mu}"""
    sample = list(isins)[:n_probe]
    pcs_list = []
    for p in [cfg.static_source] + _sources(cfg):
        if p and p not in pcs_list:
            pcs_list.append(p)
    configured = cfg.sec_template
    res = {"template": None, "changed": False, "configured": configured, "plain_ok": False}
    if not sample:
        return res

    def n_ok(tpl):
        return _recognized(client, [fill_template(tpl, cfg.ident(i), p) for i in sample for p in pcs_list])

    if n_ok(configured) > 0:
        res["template"] = configured
        return res
    for tpl in [t for t in TEMPLATE_CANDIDATES if t != configured]:
        if n_ok(tpl) > 0:
            cfg.sec_template = tpl
            res.update(template=tpl, changed=True)
            if verbose:
                ex = fill_template(tpl, cfg.ident(sample[0]), pcs_list[0])
                print(f"NOT: Bloomberg kimlik formatı {configured!r} tanınmadı; {tpl!r} çalışıyor (örnek: {ex}).\n"
                      f"     Bu çalışmada o kullanıldı. Kalıcı olması için settings.py'de "
                      f'sec_template="{tpl}" yazın.')
            return res
    res["plain_ok"] = any(_recognized(client, [fill_template(t, cfg.ident(i)) for i in sample]) > 0
                          for t in PLAIN_CANDIDATES)
    return res


def resolve_ids(client, ids: list, cfg: Config) -> list:
    """BOND.xlsx'teki Bloomberg kimliklerinin (ör. YN434207) ISIN'lerini ID_ISIN alanından bulur.
    Model içeride ISIN'le çalışır (events.csv'deki TCMB alımları ISIN'le); Bloomberg'e ise her zaman
    kimlikle gidilir (cfg.id_map = {ISIN: kimlik}). Döner: modelin anahtarları (bulunamayanlar için
    kimliğin kendisi), BOND.xlsx'teki sırayla."""
    cfg.id_map = {}
    isin_of: dict = {}
    order = [cfg.static_source] + [p for p in _sources(cfg) if p != cfg.static_source]
    for pcs in [p for p in order if p]:
        todo = [i for i in ids if i not in isin_of]
        if not todo:
            break
        secs = {fill_template(cfg.sec_template, i, pcs): i for i in todo}
        try:
            raw = client.ref(list(secs), ["ID_ISIN"])
        except Exception:
            continue
        for _, r in raw.iterrows():
            i, v = secs.get(r["security"]), r.get("ID_ISIN")
            if i is not None and isinstance(v, str) and v.strip():
                isin_of[i] = v.strip()
    keys, seen = [], set()
    for i in ids:
        k = isin_of.get(i, i)
        if k in seen:
            continue
        seen.add(k)
        keys.append(k)
        if k != i:
            cfg.id_map[k] = i
    return keys


def identifier_help(res: dict, cfg: Config) -> str:
    """resolve_template hiçbir format bulamadığında gösterilecek açıklama."""
    srcs = ", ".join(_sources(cfg))
    if res.get("plain_ok"):
        return (f"Kimlikler Bloomberg'de tanınıyor ama fiyat kaynaklarıyla ({srcs}) birlikte hiçbir kimlik kalıbı "
                "çalışmadı. Excel'de çalışan bir BDP formülünü (ör. =BDP(\"YN434207@BVAL Corp\";\"PX_LAST\")) "
                "açıp tırnak içindeki metni settings.py'de sec_template olarak yazın; kimlik yerine {id}, kaynak "
                "yerine {pcs}.")
    return ("Hiçbir kimlik Bloomberg'de tanınmadı (denenen kalıplar: "
            + ", ".join(TEMPLATE_CANDIDATES + PLAIN_CANDIDATES) + "). BOND.xlsx'in A sütunundaki kimlikleri "
            "ve Bloomberg bağlantısını kontrol edin (5_Kontrol.bat).")


def fetch_static(client: BloombergClient, isins: list[str], cfg: Config) -> pd.DataFrame:
    """Kupon, vade vb. Önce static_source (BGN) ile; tanınmayanlar şelaledeki diğer kaynaklarla denenir."""
    tried, found = [], set()
    order = [cfg.static_source] + [p for p in _sources(cfg) if p != cfg.static_source]
    for pcs in [p for p in order if p]:
        todo = [i for i in isins if i not in found]
        if not todo:
            break
        secs = [cfg.sec_id(i, pcs) for i in todo]
        raw = client.ref(secs, STATIC_FIELDS)
        raw["isin"] = raw["security"].map(dict(zip(secs, todo)))
        if "error" in raw:
            raw = raw[raw["error"].isna()]
        found |= set(raw["isin"])
        tried.append(raw)
    raw = pd.concat(tried, ignore_index=True) if tried else pd.DataFrame(columns=["isin"])
    bad = [i for i in isins if i not in set(raw["isin"])]
    if bad and len(bad) < len(isins):
        print(f"UYARI — Bloomberg'in tanımadığı {len(bad)} kâğıt (kimlik kalıbı: {cfg.sec_template!r}):",
              ", ".join(cfg.ident(b) for b in bad[:10]) + (" ..." if len(bad) > 10 else ""))
    if raw.empty:
        raise IdentifierError(f"{len(isins)} kâğıdın hiçbiri Bloomberg'de tanınmadı (kimlik kalıbı: "
                              f"{cfg.sec_template!r}, örnek: {cfg.sec_id(isins[0]) if isins else '-'}).")
    raw = raw.reset_index(drop=True)
    out = pd.DataFrame({
        "isin": raw["isin"],
        "kimlik": [cfg.ident(i) for i in raw["isin"]],
        "name": raw["NAME"] if "NAME" in raw.columns else None,
        "coupon": _num_col(raw, "CPN").fillna(0.0),
        "freq": _num_col(raw, "CPN_FREQ").fillna(0).astype(int),
        "maturity": _date_col(raw, "MATURITY"),
        "issue_date": _date_col(raw, "ISSUE_DT"),
        "kind": raw.apply(_classify, axis=1),
        "amt_out": _num_col(raw, "AMT_OUTSTANDING"),
        "currency": raw["CRNCY"] if "CRNCY" in raw.columns else None,
    })
    return out.reset_index(drop=True)


# ====================================================================== fiyat kaynağı şelalesi
PRICE_FIELDS = ["PX_LAST", "PX_MID", "PX_BID", "PX_ASK", "PX_VOLUME", "LAST_UPDATE_DT"]
# Kaynak teşhisi (kontrol.py): fiyatı gelmeyen kaynak için bakılan alanlar
DIAG_FIELDS = ["PX_LAST", "PX_MID", "PX_BID", "PX_ASK", "LAST_UPDATE_DT", "NAME"]


def _f(x) -> float:
    try:
        v = float(x)
        return v if np.isfinite(v) else np.nan
    except (TypeError, ValueError):
        return np.nan


def _d(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    try:
        return pd.Timestamp(x).normalize()
    except Exception:
        return None


STALE = "BAYAT"  # bugün güncel fiyat yok ama kaynaklarda eski fiyat var
NONE = "YOK"  # hiçbir kaynakta fiyat yok


def _note(r: dict) -> str:
    fe = r.get("field_errors")
    return f" ({fe})" if fe else ""


def choose_source(per_source: dict, sources: list, today) -> tuple:
    """Kural (Excel'deki formülle aynı; 'fiyat' = PX_LAST, o boşsa PX_MID): sırayla, LAST_UPDATE_DT =
    bugün ve fiyatı dolu olan ilk
    kaynak; hiçbiri yoksa SONUNCU kaynak (tarihine bakılmaz). Sonuncu kaynakta da fiyat yoksa:
    başka kaynakta eski fiyat varsa 'BAYAT', hiç fiyat yoksa 'YOK' (ikisi de bugünkü eğriye girmez).
    (kaynak, neden) döner."""
    today = pd.Timestamp(today).normalize()
    skipped = []
    for pcs in sources[:-1]:
        r = per_source.get(pcs) or {}
        if np.isfinite(r.get("last", np.nan)) and r.get("upd") == today:
            return pcs, ("; ".join(skipped) + "; " if skipped else "") + f"{pcs} {today.strftime('%d.%m')} güncellenmiş"
        if r.get("error"):
            skipped.append(f"{pcs} tanınmadı")
        elif not np.isfinite(r.get("last", np.nan)):
            skipped.append(f"{pcs} fiyat yok{_note(r)}")
        else:
            u = r.get("upd")
            skipped.append(f"{pcs} son güncelleme {u.date() if u is not None else '?'}")
    last_src = sources[-1]
    r = per_source.get(last_src) or {}
    why = "; ".join(skipped)
    if np.isfinite(r.get("last", np.nan)):
        return last_src, (why + "; " if why else "") + f"{last_src} kullanıldı"
    tail = f"{last_src} {'tanınmadı' if r.get('error') else 'fiyat yok' + _note(r)}"
    old_px = any(np.isfinite((per_source.get(p) or {}).get("last", np.nan)) for p in sources[:-1])
    return (STALE if old_px else NONE), (why + "; " if why else "") + tail


def last_known(per_source: dict, sources: list) -> tuple:
    """Fiyatı olan kaynaklar içinde en son güncelleneni: (kaynak, fiyat, tarih) ya da (None, nan, None)."""
    best = (None, np.nan, None)
    for pcs in sources:
        r = per_source.get(pcs) or {}
        if not np.isfinite(r.get("last", np.nan)):
            continue
        u = r.get("upd")
        if best[0] is None or (u is not None and (best[2] is None or u > best[2])):
            best = (pcs, r["last"], u)
    return best


def fetch_prices_waterfall(client: BloombergClient, isins: list[str], cfg: Config, today=None,
                           extra_fields: tuple = ()) -> pd.DataFrame:
    """BDP ile fiyat gününün fiyatı, kaynak şelalesiyle (ISL1 -> BGN -> BVAL). today = 'güncel' sayılacak
    gün (fiyat günü): hafta sonu/tatilde son iş günü — o gün güncellenen kaynak seçilir.

    Satır = ISIN. Sütunlar: her kaynak için <K>_güncelleme, <K>_fiyat, <K>_alış, <K>_satış; seçilen
    kaynak, fiyat (PX_LAST; kaynak yayımlamıyorsa PX_MID), alış, satış, hacim, fiyat_tarihi, son bilinen fiyat/tarih/kaynak, neden
    ve istenen ek alanlar. kaynak = 'BAYAT' / 'YOK' ise seri bugünkü eğriye girmez; model onu geçmiş
    fiyatlarından ve eğriden fiyatlar (rapordaki LikitOlmayan sayfası)."""
    today = pd.Timestamp(today or dt.date.today()).normalize()
    sources = _sources(cfg)
    fields = PRICE_FIELDS + [f for f in extra_fields if f not in PRICE_FIELDS]
    key = {cfg.sec_id(i, pcs): (i, pcs) for i in isins for pcs in sources}
    raw = client.ref(list(key), fields)
    data: dict = {i: {} for i in isins}
    for _, r in raw.iterrows():
        k = key.get(r["security"])
        if k is None:
            continue
        err = r.get("error") if "error" in raw.columns else None
        fe = r.get("field_errors") if "field_errors" in raw.columns else None
        px_last, px_mid = _f(r.get("PX_LAST")), _f(r.get("PX_MID"))
        # fiyat = PX_LAST; kaynak PX_LAST yayımlamıyorsa (bazı kaynaklar yalnızca alış/orta/satış verir) PX_MID
        last, fld = (px_last, "PX_LAST") if np.isfinite(px_last) else (px_mid, "PX_MID" if np.isfinite(px_mid) else None)
        rec = {"error": err if isinstance(err, str) else None, "last": last, "field": fld,
               "bid": _f(r.get("PX_BID")), "ask": _f(r.get("PX_ASK")), "volume": _f(r.get("PX_VOLUME")),
               "upd": _d(r.get("LAST_UPDATE_DT")), "field_errors": fe if isinstance(fe, str) else None}
        for f in extra_fields:
            rec[f] = r.get(f)
        data[k[0]][k[1]] = rec
    rows = []
    for i in isins:
        ps = data[i]
        src, why = choose_source(ps, sources, today)
        row = {"isin": i, "kimlik": cfg.ident(i)}
        for pcs in sources:
            r = ps.get(pcs) or {}
            u = r.get("upd")
            row[f"{pcs}_güncelleme"] = u.date() if u is not None else None
            row[f"{pcs}_fiyat"] = r.get("last", np.nan)
            row[f"{pcs}_alan"] = r.get("field")
            row[f"{pcs}_alış"] = r.get("bid", np.nan)
            row[f"{pcs}_satış"] = r.get("ask", np.nan)
        c = ps.get(src) or {}
        u = c.get("upd")
        lk_src, lk_px, lk_upd = last_known(ps, sources)
        row.update({"kaynak": src, "fiyat": c.get("last", np.nan), "alış": c.get("bid", np.nan),
                    "satış": c.get("ask", np.nan), "hacim": c.get("volume", np.nan),
                    "fiyat_tarihi": u.date() if u is not None else None,
                    "son_bilinen_kaynak": lk_src, "son_bilinen_fiyat": lk_px,
                    "son_bilinen_tarih": lk_upd.date() if lk_upd is not None else None, "neden": why})
        for f in extra_fields:
            row[f] = c.get(f)
        rows.append(row)
    return pd.DataFrame(rows)


AUTH_WORDS = ("auth", "entitle", "subscri", "permission", "privilege", "not allowed", "restricted")


def diagnose_source(client, isins: list, pcs: str, cfg: Config, n: int = 3) -> pd.DataFrame:
    """Fiyatı gelmeyen bir kaynak için birkaç ISIN'de, ayardaki ve diğer kimlik formatlarıyla
    DIAG_FIELDS alanlarını ister; Bloomberg'in döndürdüğü değerleri ve hata mesajlarını tablo yapar."""
    tpls = [cfg.sec_template] + [t for t in TEMPLATE_CANDIDATES if t != cfg.sec_template]
    rows = []
    for tpl in tpls:
        secs = {fill_template(tpl, cfg.ident(i), pcs): i for i in isins[:n]}
        try:
            raw = client.ref(list(secs), DIAG_FIELDS)
        except Exception as e:
            rows.append({"kaynak": pcs, "kimlik_formatı": tpl, "hata": f"istek başarısız: {e}"})
            continue
        for _, r in raw.iterrows():
            err = r.get("error") if "error" in raw.columns else None
            fe = r.get("field_errors") if "field_errors" in raw.columns else None
            rec = {"kaynak": pcs, "kimlik_formatı": tpl, "isin": secs.get(r["security"]), "kimlik": r["security"]}
            for f in DIAG_FIELDS:
                v = r.get(f) if f in raw.columns else None
                rec[f] = None if v is None or (isinstance(v, float) and np.isnan(v)) else v
            rec["hata"] = err if isinstance(err, str) else (fe if isinstance(fe, str) else None)
            rows.append(rec)
    return pd.DataFrame(rows)


def diagnosis_text(diag: pd.DataFrame, pcs: str, cfg: Config) -> str:
    """diagnose_source sonucundan tek cümlelik yorum."""
    if diag is None or diag.empty:
        return f"{pcs} için teşhis yapılamadı."
    have = lambda d, f: d[f].notna() if f in d else pd.Series(False, index=d.index)  # noqa: E731
    cur = diag[diag["kimlik_formatı"] == cfg.sec_template]
    msgs = cur["hata"].dropna().astype(str)
    if len(msgs) and msgs.str.lower().str.contains("|".join(AUTH_WORDS)).any():
        return (f"{pcs}: Bloomberg yetki/abonelik hatası veriyor ({msgs.iloc[0]}). Terminal'de görünse de "
                f"Excel/API ile indirme izniniz yok; Bloomberg temsilcinize {pcs} erişimini sorun.")
    if have(cur, "PX_MID").any() or have(cur, "PX_BID").any():
        return (f"{pcs}: PX_LAST boş ama orta/alış fiyatı geliyor; program artık PX_MID'i kullanıyor "
                f"(ör. {cur.loc[have(cur, 'PX_MID') | have(cur, 'PX_BID'), 'kimlik'].iloc[0]}).")
    other = diag[(diag["kimlik_formatı"] != cfg.sec_template) & (have(diag, "PX_LAST") | have(diag, "PX_MID"))]
    if len(other):
        t = other["kimlik_formatı"].iloc[0]
        return (f"{pcs}: ayardaki kimlik formatıyla fiyat gelmiyor ama {t!r} ile geliyor "
                f"(ör. {other['kimlik'].iloc[0]}). Excel'de bu formatla deneyin ve bize bildirin.")
    if have(cur, "NAME").any():
        m = f" Bloomberg'in mesajı: {msgs.iloc[0]}." if len(msgs) else ""
        return (f"{pcs}: seri tanınıyor ama {pcs} kaynağında hiçbir fiyat alanı (PX_LAST/PX_MID/PX_BID/PX_ASK) "
                f"dolu değil.{m} Terminal'de seriyi açıp ALLQ'da {pcs} satırının kodunu kontrol edin; kod "
                f"farklıysa (ör. bölgesel BVAL kodu) settings.py > price_sources'a onu yazın.")
    m = f" ({msgs.iloc[0]})" if len(msgs) else ""
    return f"{pcs}: bu kimlikler Bloomberg'de tanınmıyor{m}."


def waterfall_summary(detail: pd.DataFrame, cfg: Config) -> list:
    """fetch_prices_waterfall sonucunu okunur satırlara çevirir: [(düzey, metin), ...]
    düzey: 'BİLGİ' / 'UYARI'."""
    sources = _sources(cfg)
    out = []
    if detail is None or not len(detail):
        return out
    counts = detail["kaynak"].value_counts()
    order = [x for x in sources + [STALE, NONE] if x in counts.index]
    out.append(("BİLGİ", "Seçilen kaynaklar: " + ", ".join(f"{k}: {counts[k]}" for k in order)))
    st = detail[detail["kaynak"] == STALE]
    if len(st):
        dates = pd.to_datetime(st["son_bilinen_tarih"], errors="coerce").dropna()
        rng = (f" Son fiyatları {dates.min().strftime('%d.%m.%Y')} - {dates.max().strftime('%d.%m.%Y')} tarihli."
               if len(dates) else "")
        def lab(r):
            k = getattr(r, "kimlik", r.isin)
            return k if k == r.isin else f"{k}/{r.isin}"

        names = ", ".join(f"{lab(r)} ({pd.Timestamp(r.son_bilinen_tarih).strftime('%d.%m') if r.son_bilinen_tarih else '?'})"
                          for r in st.head(12).itertuples())
        out.append(("UYARI", f"{len(st)} seride fiyat gününde güncel fiyat yok (BAYAT): {'/'.join(sources[:-1])} "
                             f"o gün güncellenmemiş, {sources[-1]} fiyatı da yok.{rng} Bu seriler bugünkü eğriye girmez; "
                             f"model adil fiyatlarını eğri + spread geçmişinden hesaplar (dibs_egri raporu, "
                             f"LikitOlmayan sayfası). Seriler: {names}{' ...' if len(st) > 12 else ''}"))
    no = detail[detail["kaynak"] == NONE]
    if len(no):
        out.append(("UYARI", f"{len(no)} seride hiçbir kaynakta fiyat yok: {', '.join(no['kimlik'].astype(str)[:12])}"
                             f"{' ...' if len(no) > 12 else ''} (vadesi dolmuş ya da yanlış kimlik olabilir)"))
    # sonuncu kaynak (BVAL) neden boş? Bloomberg'in alan hatası mesajları
    last = sources[-1]
    missing = detail[detail["kaynak"].isin([STALE, NONE])]
    if len(missing):
        msgs = missing["neden"].astype(str)
        auth = msgs[msgs.str.lower().str.contains("|".join(AUTH_WORDS))]
        if len(auth):
            out.append(("UYARI", f"{last} için Bloomberg yetki/abonelik hatası veriyor ({len(auth)} seri): "
                                 f"{auth.iloc[0]}. {last} verisine erişim izni için Bloomberg temsilcinize sorun."))
    return out


def waterfall_to_quotes(detail: pd.DataFrame, date) -> pd.DataFrame:
    """fetch_prices_waterfall çıktısını model şemasına (date, isin, bid, ask, last, volume, source) çevirir."""
    d = detail[~detail["kaynak"].isin([STALE, NONE])]  # bayat/fiyatsız seriler bugünkü eğriye girmez
    return pd.DataFrame({"date": pd.Timestamp(date).normalize(), "isin": d["isin"].values,
                         "bid": d["alış"].values, "ask": d["satış"].values, "last": d["fiyat"].values,
                         "volume": d["hacim"].values, "source": d["kaynak"].values})


def fetch_quotes_history(client: BloombergClient, isins: list[str], start, end, cfg: Config) -> pd.DataFrame:
    """BDH ile geçmiş fiyatlar, aynı şelaleyle. Geçmişte LAST_UPDATE_DT olmadığından bir kaynağın o
    günkü fiyatı şu durumda 'güncellenmemiş' sayılır: o gün için satır yok, PX_LAST boş ya da
    PX_LAST/alış/satış bir önceki günle aynı ve hacim yok (taşınmış fiyat). Sonuncu kaynak (BVAL)
    fiyatı varsa her zaman kabul edilir."""
    cols = ["date", "isin", "bid", "ask", "last", "volume", "source"]
    sources = _sources(cfg)
    frames = []
    for rank, pcs in enumerate(sources):
        secs = [cfg.sec_id(i, pcs) for i in isins]
        raw = client.hist(secs, QUOTE_FIELDS, start, end)
        if raw.empty:
            continue
        frames.append(pd.DataFrame({
            "date": pd.to_datetime(raw["date"]).dt.normalize(),
            "isin": raw["security"].map(dict(zip(secs, isins))),
            "bid": _num_col(raw, "PX_BID"),
            "ask": _num_col(raw, "PX_ASK"),
            "last": _num_col(raw, "PX_LAST").fillna(_num_col(raw, "PX_MID")),
            "volume": _num_col(raw, "PX_VOLUME"),
            "source": pcs, "rank": rank,
        }))
    if not frames:
        return pd.DataFrame(columns=cols)
    df = pd.concat(frames, ignore_index=True).sort_values(["isin", "rank", "date"])
    g = df.groupby(["isin", "rank"])

    def same(c):
        prev = g[c].shift()
        return (df[c] == prev) | (df[c].isna() & prev.isna())

    carried = same("last") & same("bid") & same("ask") & (df["volume"].fillna(0) == 0)
    final = df["rank"] == len(sources) - 1
    ok = df["last"].notna() & (final | ~carried)
    out = df[ok].sort_values(["date", "isin", "rank"]).drop_duplicates(["date", "isin"], keep="first")
    return out[cols].reset_index(drop=True)


def fetch_quotes_live(client: BloombergClient, isins: list[str], cfg: Config,
                      date: dt.date | None = None) -> pd.DataFrame:
    """Bugünün satırı (BDP, kaynak şelalesiyle)."""
    d = pd.Timestamp(date or dt.date.today()).normalize()
    return waterfall_to_quotes(fetch_prices_waterfall(client, isins, cfg, d), d)


def fetch_anchor_history(client: BloombergClient, start, end, cfg: Config) -> pd.DataFrame:
    if not cfg.anchor_ticker:
        return pd.DataFrame(columns=["date", "rate"])
    raw = client.hist([cfg.anchor_ticker], [cfg.anchor_field], start, end)
    if raw.empty:
        return pd.DataFrame(columns=["date", "rate"])
    return pd.DataFrame({"date": pd.to_datetime(raw["date"]).dt.normalize(),
                         "rate": pd.to_numeric(raw[cfg.anchor_field], errors="coerce")})


def annotate_yield_quotes(detail: pd.DataFrame, static: pd.DataFrame, valor, cfg: Config) -> pd.DataFrame:
    """Kuponsuz senetlerde kaynağın fiyat yerine basit faiz verdiği satırları işaretler; modelin kullandığı
    fiyatı (100/(1+faiz×gün/365)) ayrı sütuna yazar. Excel kontrolü ham PX_LAST'la yapılır."""
    from .data import looks_like_yield, simple_yield_to_price

    d = detail.copy()
    st = static.set_index("isin")
    days = []
    zero = []
    for i in d["isin"]:
        if i in st.index:
            r = st.loc[i]
            days.append((pd.Timestamp(r["maturity"]) - pd.Timestamp(valor)).days)
            zero.append(str(r.get("kind", "")).upper() == "ZERO" or float(r.get("coupon") or 0) == 0.0)
        else:
            days.append(float("nan"))
            zero.append(False)
    days = pd.Series(days, index=d.index, dtype=float)
    zero = pd.Series(zero, index=d.index)
    m = zero & pd.Series(looks_like_yield(d["fiyat"].values, days.values, cfg), index=d.index)
    d["kotasyon"] = ["basit faiz" if x else "fiyat" for x in m]
    d["modelin_fiyatı"] = d["fiyat"].where(~m, simple_yield_to_price(d["fiyat"].values, days.values))
    return d

