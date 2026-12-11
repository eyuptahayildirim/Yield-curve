"""Kullanıcı ayarları — sadece bu dosyayı düzenlemeniz yeterli."""
from pathlib import Path

from dibs_curve.config import Config

CFG = Config(
    # Bloomberg bağlantısı (Terminal'in çalıştığı makinede varsayılanlar genelde doğrudur)
    bbg_host="localhost",
    bbg_port=8194,
    # Bloomberg kimliği. {isin} ve {pcs} (fiyat kaynağı) doldurulur; "/isin/{isin}@{pcs}" Bloomberg
    # API'nin resmi formatıdır (ör. /isin/TRB100227T13@BGN). Bu format tanınmazsa program bilinen
    # diğer formatları ("{isin}@{pcs} Govt", "{isin} {pcs} ISIN" ...) kendisi dener, çalışanı kullanır
    # ve ekrana yazar; o zaman buraya onu yazın.
    sec_template="/isin/{isin}@{pcs}",
    # Fiyat kontrol Excel'indeki BDP formüllerinin kimlik kalıbı: =BDP("TRB100227T13 BGN ISIN";"PX_LAST")
    # gibi. Excel'de B2 hücresinden de değiştirilebilir.
    excel_sec_template="{isin} {pcs} ISIN",
    # Fiyat kaynağı sırası: her seri için ISL1'in LAST_UPDATE_DT'si bugünse ISL1, değilse BGN'nin
    # LAST_UPDATE_DT'si bugünse BGN, o da değilse BVAL. Fiyat = seçilen kaynağın PX_LAST'ı.
    price_sources=("ISL1", "BGN", "BVAL"),
    static_source="BGN",  # kupon/vade gibi sabit bilgilerin çekildiği kaynak
    price_field="last",  # modelin fiyatı: seçilen kaynağın PX_LAST'ı ("mid" = alış-satış ortası)
    # Gecelik çıpa: TLREF (BIST TLREF endeksi), PX_LAST yüzde olarak
    anchor_ticker="BISTTREF Index",
    settle_lag_days=0,  # T+0
    # Gösterge tahvilleri elle sabitlemek isterseniz ISIN listesi; boşsa hacme göre otomatik
    benchmark_isins=[],
    signal_source="pc",
    carry_horizon_days=30,
    # Bireysel stopaj varsayımı: %0 uygulaması 31.12.2026'ya kadar alınan DİBS'ler için geçerli.
    # Uzatılmazsa 1 Ocak'tan sonra yapılan alımlar için 10 yazın (vergi ekibiyle teyit edin).
    retail_withholding_pct=0.0,
    # Kalman bulutu (olasılıksal eğri). Kapatmak için False.
    use_kalman=True,
)

# Evren: her satırda bir ISIN (ör. Bloomberg SRCH ile TL cinsi Hazine tahvillerini listeleyip
# ISIN sütununu dışa aktarın). TÜFE/TLREF'li ve kira sertifikaları otomatik ayrılır.
UNIVERSE_FILE = Path(__file__).parent / "universe.csv"
LOOKBACK_DAYS = 250  # kaç iş günü geçmiş (z-skor, spread geçmişi ve backtest için)

# Olay takvimi (TCMB doğrudan alımları, Hazine geri alımları, rejim değişiklikleri) — elle tutulur.
EVENTS_FILE = Path(__file__).parent / "events.csv"
# Desk'in PPK senaryoları (karar başına olası değişimler ve olasılıklar) — isteğe bağlı.
SCENARIOS_FILE = Path(__file__).parent / "ppk_scenarios.csv"


def load_optional_inputs():
    """events.csv ve ppk_scenarios.csv varsa ve doluysa yükler."""
    from dibs_curve.events import load_events_csv
    from dibs_curve.scenarios import load_scenarios_csv

    ev = sc = None
    if EVENTS_FILE.exists():
        ev = load_events_csv(EVENTS_FILE)
        ev = ev if len(ev) else None
    if SCENARIOS_FILE.exists():
        sc = load_scenarios_csv(SCENARIOS_FILE)
        sc = sc if len(sc) else None
    return ev, sc


def load_universe() -> list[str]:
    if not UNIVERSE_FILE.exists():
        raise FileNotFoundError(f"{UNIVERSE_FILE} yok. Her satıra bir ISIN yazın (başlık: isin).")
    lines = [l.strip().split(",")[0] for l in UNIVERSE_FILE.read_text(encoding="utf-8").splitlines()]
    return [l for l in lines if l and l.lower() != "isin" and not l.startswith("#")]
