"""Kullanıcı ayarları — sadece bu dosyayı düzenlemeniz yeterli."""
from pathlib import Path

from dibs_curve.config import Config

CFG = Config(
    # Bloomberg bağlantısı (Terminal'in çalıştığı makinede varsayılanlar genelde doğrudur)
    bbg_host="localhost",
    bbg_port=8194,
    # Bloomberg kimlik kalıbı. {id} = BOND.xlsx'in A sütunundaki kimlik (ör. YN434207), {pcs} = fiyat
    # kaynağı. Excel'deki =BDP("YN434207@BVAL Corp";"LAST_UPDATE_DT") ile aynı biçim. Tanınmazsa program
    # bilinen diğer kalıpları kendisi dener, çalışanı kullanır ve ekrana yazar.
    sec_template="{id}@{pcs} Corp",
    # Fiyat kontrol Excel'indeki BDP formüllerinin kalıbı (Excel'de B2 hücresinden de değişir)
    excel_sec_template="{id}@{pcs} Corp",
    # Fiyat kaynağı sırası: her seri için ISL1'in LAST_UPDATE_DT'si fiyat günüyse ISL1, değilse BGN'nin
    # LAST_UPDATE_DT'si fiyat günüyse BGN, o da değilse BVAL. Fiyat = seçilen kaynağın PX_LAST'ı.
    # Fiyat günü = bugün iş günüyse bugün; hafta sonu/tatilde son iş günü (tatiller.csv, panel > Takvim).
    price_sources=("ISL1", "BGN", "BVAL"),
    static_source="BGN",  # kupon/vade gibi sabit bilgilerin çekildiği kaynak
    price_field="last",  # modelin fiyatı: seçilen kaynağın PX_LAST'ı ("mid" = alış-satış ortası)
    # Gecelik çıpa: TLREF (BIST TLREF endeksi), PX_LAST yüzde olarak
    anchor_ticker="BISTTREF Index",
    settle_lag_days=1,  # T+1: valör = fiyat günü + 1 iş günü (pazartesi -> salı; cumartesi/cuma fiyatı -> pazartesi)
    # Gösterge tahviller (ISIN): 2 yıl, 5 yıl, 10 yıl. Boş liste = hacme göre otomatik (1 yıldan uzunlar)
    benchmark_isins=["TRT130928T38", "TRT160431T35", "TRT050935T13"],
    signal_source="pc",
    carry_horizon_days=30,  # taşıma ufku (gün); fonlama = TLREF + funding_spread_bp (panel > Fonlama)
    # Bireysel stopaj varsayımı: %0 uygulaması 31.12.2026'ya kadar alınan DİBS'ler için geçerli.
    # Uzatılmazsa 1 Ocak'tan sonra yapılan alımlar için 10 yazın (vergi ekibiyle teyit edin).
    retail_withholding_pct=0.0,
    # Kalman bulutu (olasılıksal eğri). Kapatmak için False.
    use_kalman=True,
)

# Evren: kurulum klasöründeki BOND.xlsx — ilk sayfanın A sütunu (A1 başlık) Bloomberg kimlikleri
# (ör. YN434207). BOND.xlsx yoksa universe.csv (her satırda bir ISIN). TÜFE/TLREF'li ve kira
# sertifikaları otomatik ayrılır.
UNIVERSE_FILE = Path(__file__).parent / "universe.csv"
BOND_FILE = Path(__file__).parent / "BOND.xlsx"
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
    """BOND.xlsx varsa ondaki kimlikler, yoksa universe.csv'deki ISIN'ler (bkz. dibs_curve/universe.py)."""
    from dibs_curve.universe import load_universe as _load

    return _load()
