"""Panelden değiştirilen ayarlar: kurulum klasöründeki ayarlar.json.

settings.py varsayılanları tutar; ayarlar.json'daki değerler onların üstüne yazılır. Böylece
settings.py'yi elle düzenlemeden, panelden (0_Panel.bat) ayar değiştirilebilir. Bütün programlar
(run_bloomberg, fiyat_kontrol, kontrol, run_csv) başlarken apply_overrides(CFG) çağırır.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import fields as dc_fields
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "ayarlar.json"

# (anahtar, etiket, tür, grup, açıklama)
FIELDS = [
    ("benchmark_isins", "Gösterge tahviller (ISIN)", "list", "Eğri",
     "2 yıl, 5 yıl, 10 yıl göstergeleri; virgülle. Boş = hacme göre otomatik (1 yıldan uzunlar)."),
    ("lookback_days", "Geçmiş (iş günü)", "int", "Eğri",
     "z-skor, spread geçmişi ve backtest için kaç iş günü geriye gidilsin."),
    ("settle_lag_days", "Valör gecikmesi (iş günü)", "int", "Eğri",
     "Valör = fiyat günü + bu kadar iş günü. 1 = T+1 (pazartesi → salı; hafta sonu, cuma fiyatıyla → pazartesi); 0 = T+0. Türkiye takvimi (Takvim sayfası)."),
    ("lam_anchor", "TLREF çıpa ağırlığı", "float", "Eğri",
     "Büyüdükçe ilk segment TLREF'e daha sıkı bağlanır. TLREF koridor üstünü izlerken küçük tutun (0,0001)."),
    ("policy_rate_pct", "Politika faizi (%)", "float", "Eğri",
     "TCMB bir hafta vadeli repo faizi. Grafikte çizgi, kısa uç bazı ve fonlama tabanı için; PPK sonrası güncelleyin."),
    ("use_kalman", "Kalman bulutu", "bool", "Eğri", "Olasılıksal eğri (belirsizlik bantları)."),
    ("ppk_dates", "PPK karar tarihleri", "datelist", "PPK", "TCMB PPK toplantı tarihleri (karar günü)."),
    ("ppk_effective_lag_days", "Kararın geçerli olduğu gün farkı", "int", "PPK", "Karar gününden kaç gün sonra."),
    ("price_sources", "Fiyat kaynağı sırası", "list", "Bloomberg",
     "Sırayla: LAST_UPDATE_DT fiyat günüyse (hafta sonu/tatilde son iş günü) o kaynak; değilse sonraki; sonuncusu tarihine bakılmadan."),
    ("sec_template", "Bloomberg kimlik kalıbı", "str", "Bloomberg",
     "{id} = BOND.xlsx'teki kimlik, {pcs} = kaynak. Ör. {id}@{pcs} Corp"),
    ("excel_sec_template", "Fiyat kontrol Excel'i kimlik kalıbı", "str", "Bloomberg", "Excel'de B2 hücresi."),
    ("static_source", "Sabit bilgi kaynağı", "str", "Bloomberg", "Kupon, vade vb. bu kaynaktan çekilir."),
    ("anchor_ticker", "TLREF tickerı", "str", "Bloomberg", "Ör. BISTTREF Index"),
    ("bbg_host", "Bloomberg sunucu", "str", "Bloomberg", "Terminal'in olduğu makinede localhost."),
    ("bbg_port", "Bloomberg port", "int", "Bloomberg", "Genelde 8194."),
    ("min_days_to_maturity", "Eğriye girmek için en az vade (gün)", "int", "Veri temizliği",
     "Vadesine bundan az kalan seri eğriye girmez."),
    ("gross_screen_bp", "Kaba veri hatası eşiği (bp)", "float", "Veri temizliği",
     "Vadece en yakın komşularının medyanından bu kadar sapan fiyat atılır."),
    ("benchmark_gross_bp", "Göstergede kaba sapma eşiği (bp)", "float", "Veri temizliği",
     "Gösterge de olsa eğriden bu kadar sapan fiyat atılır."),
    ("fit_max_rmse_bp", "Kötü gün RMSE eşiği (bp)", "float", "Veri temizliği",
     "Bunu aşan gün istatistiklere ve Kalman'a girmez."),
    ("z_entry", "Sinyal giriş z-skoru", "float", "Sinyal", "|z| bunu aşınca AL/SAT."),
    ("z_exit", "Sinyal çıkış z-skoru", "float", "Sinyal", "Backtest'te pozisyon kapanışı."),
    ("cost_mult", "Maliyet katı (× makas)", "float", "Sinyal", "Avantaj bu kadar makası aşmalı."),
    ("max_hold_days", "En uzun tutma (gün)", "int", "Sinyal", "Backtest."),
    ("funding_spread_bp", "Fonlama: TLREF + (bp)", "float", "Fonlama",
     "Raporun taşıma hesabındaki fonlama maliyeti. Ör. 100 = TLREF + 100 bp, -100 = TLREF - 100 bp."),
    ("carry_horizon_days", "Taşıma ufku (gün)", "int", "Fonlama", "Taşıma/kayma ve başabaş hesabının ufku."),
    ("tahmin_model", "Eğri beklentisi modeli", "str", "Tahmin",
     "otomatik (geri teste göre), RY, VADELİ, ORT ya da TIMESFM. Otomatikte hiçbir model rastgele yürüyüşü geçemezse beklenti 0."),
    ("tahmin_min_beceri_pct", "Model seçimi için en az beceri (%)", "float", "Tahmin",
     "Geri testte rastgele yürüyüşe göre hata azalması bunun altındaysa model seçilmez."),
    ("use_timesfm", "TimesFM kullan", "bool", "Tahmin", "Kuruluysa (6_TimesFM_Kur.bat) tahmine ve geri teste girer."),
    ("timesfm_python", "TimesFM Python yolu", "str", "Tahmin",
     "Boş = kurulum klasöründeki timesfm_env. Kendi Python 3.10+ ortamınızı kullanacaksanız python.exe yolunu yazın."),
    ("timesfm_model", "TimesFM model klasörü", "str", "Tahmin",
     "Boş = modeller\\timesfm-2.5-200m-pytorch; o da yoksa Hugging Face'ten (google/timesfm-2.5-200m-pytorch)."),
    ("portfoy_islem_min_bp", "Takas için en az kazanç (yıllık bp)", "float", "Portföy",
     "İki bacağın yarım makası düşüldükten sonra DV01-eşit takas bu kadar yıllık bp kazandırmalı."),
    ("portfoy_spread_donus", "Spread kapanışını beklentiye kat", "bool", "Portföy",
     "Eğriye göre ucuz/pahalı serinin sapması geçmiş yarı ömrüyle kapanır varsayımı."),
    ("retail_withholding_pct", "Bireysel stopaj (%)", "float", "Vergi", "Vergi sonrası getiri hesabı için."),
]
KEYS = {f[0] for f in FIELDS}
_TUPLE_KEYS = {"price_sources"}


def load(path: Path = FILE) -> dict:
    if not Path(path).exists():
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if k in KEYS}
    except Exception:
        return {}


def parse_number(v) -> float:
    """Türkçe ve İngilizce yazımı okur: '37,5', '37.5', '0,0001', '1.500' (bin beş yüz), '1.234,5',
    '1,234.5', '+100', '−100', '%36', '25 bp'. Okunamazsa ValueError."""
    if isinstance(v, bool):
        raise ValueError("sayı değil")
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().lower().replace("\u2212", "-").replace("\u00a0", "").replace(" ", "")
    for junk in ("%", "bp", "tl", "+"):
        s = s.replace(junk, "")
    if not s:
        raise ValueError("boş")
    neg = s.startswith("-")
    s = s.lstrip("-")
    if "." in s and "," in s:  # sondaki ayırıcı ondalık
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        s = s.replace("," if dec == "." else ".", "").replace(dec, ".")
    elif "," in s:
        s = s.replace(",", "") if s.count(",") > 1 else s.replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    elif "." in s:
        whole, frac = s.split(".")
        if len(frac) == 3 and whole not in ("", "0"):  # 1.500 = bin beş yüz (Türkçe binlik)
            s = whole + frac
    x = float(s)
    return -x if neg else x


def _coerce(kind: str, v):
    if kind == "int":
        x = parse_number(v)
        if abs(x - round(x)) > 1e-9:
            raise ValueError("tam sayı olmalı")
        return int(round(x))
    if kind == "float":
        return parse_number(v)
    if kind == "bool":
        if isinstance(v, str):
            return v.strip().lower() in ("1", "true", "evet", "açık", "on", "yes")
        return bool(v)
    if kind == "str":
        return str(v).strip()
    if kind in ("list", "datelist"):
        if isinstance(v, str):
            v = [x for x in v.replace(";", ",").replace("\n", ",").split(",")]
        out = [str(x).strip() for x in v if str(x).strip()]
        if kind == "datelist":
            out = sorted({dt.date.fromisoformat(x[:10]).isoformat() for x in out})
        return out
    return v


def validate(values: dict) -> dict:
    """Panelden gelen değerleri türlerine çevirir; hatalı alan varsa ValueError (alan adıyla)."""
    kinds = {k: t for k, _, t, _, _ in FIELDS}
    out = {}
    for k, v in values.items():
        if k not in kinds or v is None or v == "":
            if k in kinds and kinds[k] in ("list", "datelist") and v in ("", []):
                out[k] = []
            continue
        try:
            out[k] = _coerce(kinds[k], v)
        except Exception as e:
            label = next(f[1] for f in FIELDS if f[0] == k)
            raise ValueError(f"{label}: geçersiz değer ({v!r}) — sayılarda virgül ya da nokta kullanabilirsiniz") from e
    if "price_sources" in out and not out["price_sources"]:
        raise ValueError("Fiyat kaynağı sırası boş olamaz")
    for k in ("sec_template", "excel_sec_template"):
        if k in out and "{id}" not in out[k] and "{isin}" not in out[k]:
            raise ValueError(f"{k}: kalıpta {{id}} olmalı")
    return out


LABELS = {f[0]: f[1] for f in FIELDS}


def merge_and_save(stored: dict, incoming: dict, reset: list | None = None, path: Path = FILE) -> tuple[dict, dict, list]:
    """Panelden gelen değerleri doğrular (hatalıysa ValueError, alan adıyla) ve kayıtlı değerlerin üstüne
    yazar. Kayıtlı değerlerden artık geçersiz olanlar (eski sürüm vb.) kaydı engellemez, atılır.
    Döner: (kaydedilen tümü, bu kez değişen, atılan eski alanlar)."""
    new = validate(incoming or {})
    keep, dropped = {}, []
    for k, v in stored.items():
        if k in (reset or []):
            continue
        try:
            keep.update(validate({k: v}))
        except ValueError:
            dropped.append(k)
    changed = {k: v for k, v in new.items() if keep.get(k) != v}
    keep.update(new)
    return save(keep, path), changed, dropped


def save(values: dict, path: Path = FILE) -> dict:
    clean = validate(values)
    Path(path).write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    return clean


def apply_overrides(cfg, lookback_days: int | None = None, path: Path = FILE) -> int | None:
    """ayarlar.json'daki değerleri cfg'ye yazar. Döner: (varsa) geçmiş gün sayısı."""
    vals = load(path)
    names = {f.name for f in dc_fields(cfg)}
    for k, v in vals.items():
        if k == "lookback_days":
            lookback_days = int(v)
        elif k in names:
            setattr(cfg, k, tuple(v) if k in _TUPLE_KEYS else v)
    return lookback_days


def describe(cfg, lookback_days: int, path: Path = FILE) -> list:
    """Panel formu için: her alanın etiketi, türü, grubu, açıklaması, geçerli değeri ve panelden değişip değişmediği."""
    vals = load(path)
    out = []
    for k, label, kind, group, help_ in FIELDS:
        cur = lookback_days if k == "lookback_days" else getattr(cfg, k, None)
        if isinstance(cur, tuple):
            cur = list(cur)
        out.append({"key": k, "label": label, "type": kind, "group": group, "help": help_, "value": cur,
                    "overridden": k in vals})
    return out
