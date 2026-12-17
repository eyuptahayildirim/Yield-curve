"""İnce ayar dosyası: tüm parametreler burada.

Kodun geri kalanı sabit sayı içermez; bir şeyi değiştirmek istediğinde
önce buraya bak. İstersen `config.json` ile de üzerine yazabilirsin
(bkz. `load_config`).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class DataConfig:
    raw_dir: str = str(ROOT / "data" / "raw")          # Bloomberg dosyalarının konduğu klasör
    file_glob: str = "*.*"                              # .csv, .xlsx, .xlsm, .parquet hepsi okunur
    depth_dir: str = str(ROOT / "data" / "depth")       # ekran okuyucunun (GS derinlik) yazdığı CSV'ler
    source_timezone: str = "UTC"                        # Dosyadaki saat dilimi (ör. "Europe/Istanbul")
    bar_seconds: int = 60                               # Karar aralığı: saniyelik veri 1 dk barlara toplanır
    max_spread_pips: float = 5.0                        # Bundan geniş spread'li kotasyonlar atılır
    pip: float = 0.0001


@dataclass
class FeatureConfig:
    mom_window: int = 15          # dk, momentum penceresi
    ema_window: int = 60          # dk, ortalamaya dönüş referansı
    vol_short: int = 5            # dk
    vol_long: int = 60            # dk
    spread_window: int = 120      # dk, spread z-skoru penceresi
    salience_z: float = 1.0       # |z| bunu aşınca "olay" sayılır (sıra tespiti için)
    salience_lookback: int = 120  # dk, olay zamanını ararken geriye bakış
    macro_window: int = 60        # dk, faiz farkı / DXY değişim penceresi (veri varsa)
    horizon: int = 120            # dk, tahmin edilen yön ufku (pozisyon süresiyle uyumlu)
    clip_z: float = 4.0


@dataclass
class ModelConfig:
    # Kuantum-biliş modeli: her özellik bir SU(2) dönmesi; dönmeler
    # olayların zaman sırasına göre uygulanır, bu yüzden A→B ≠ B→A.
    learning_rate: float = 0.03
    epochs: int = 600             # en fazla; doğrulama AUC'si düzelmezse erken durur
    restarts: int = 3             # farklı rastgele başlangıç; en iyi doğrulama kaybı seçilir
    val_fraction: float = 0.2     # eğitim diliminin sonundaki bu kısım doğrulama (kronolojik)
    patience: int = 150           # bu kadar epoch doğrulama AUC'si iyileşmezse dur
    min_epochs: int = 100         # bundan önce durma / seçme yok
    eval_every: int = 10          # doğrulama kontrol sıklığı (epoch)
    balanced: bool = True         # yukarı/aşağı eşit ağırlık: dönemin trendi modele yön eğilimi olarak girmesin
    l2: float = 1e-3
    fd_eps: float = 1e-4          # sayısal türev adımı
    batch_size: int = 8000
    train_fraction: float = 0.7   # kronolojik ayrım: ilk %70 eğitim
    seed: int = 7
    params_path: str = str(ROOT / "outputs" / "model_params.json")


@dataclass
class StrategyConfig:
    entry_edge: float = 0.10      # |P(yukarı) - 0.5| bunu aşarsa AL/SAT önerisi
    exit_edge: float = 0.10       # min süre dolduktan sonra ters sinyal bu kadar güçlüyse kapat
    min_hold_min: int = 45
    max_hold_min: int = 240       # en fazla birkaç saat (4 saat)
    # Stop / kâr al: volatiliteye göre (σ = 1 dk mid oynaklığı × √ufuk), sınırlar arasında
    vol_window: int = 60          # dk, σ hesabı
    sl_sigma: float = 1.0         # stop = sl_sigma × σ_ufuk
    tp_sigma: float = 1.8         # kâr al = tp_sigma × σ_ufuk
    sl_min_pips: float = 12.0
    sl_max_pips: float = 35.0
    tp_min_pips: float = 20.0
    tp_max_pips: float = 70.0
    min_reward_risk: float = 1.5  # kâr al en az stop × bu
    breakeven_at: float = 0.5     # fiyat kâr al yolunun bu kadarını gidince stop girişe çekilir (0 = kapalı)
    cooldown_min: int = 30        # kapanıştan sonra bekleme
    max_trades_per_day: int = 6
    trade_hours_utc: tuple = (6, 20)   # sadece bu saatlerde yeni pozisyon (Londra+NY)
    friday_flat_hour_utc: int = 20     # cuma bu saatte her şeyi kapat
    daily_target_pips: float = 100.0   # gün içi gerçekleşen kâr bunu geçince yeni pozisyon açılmaz
    daily_stop_pips: float = 50.0      # gün içi zarar bunu geçince o gün yeni pozisyon açılmaz


@dataclass
class RiskConfig:
    trade_size_eur: float = 1_000_000.0        # her işlem 1 milyon EUR (1 pip = 100 USD)
    max_position_eur: float = 1_000_000.0      # anlık pozisyon limiti
    daily_volume_limit_usd: float = 25_000_000.0  # günlük işlem hacmi limiti (alış+satış nominal)
    allow_close_over_volume: bool = True       # limit dolsa bile açık pozisyon kapatılabilir


@dataclass
class BrokerConfig:
    # Sanal broker: alış ask'tan, satış bid'den dolar.
    slippage_pips: float = 0.1
    commission_per_million_usd: float = 5.0
    starting_cash_usd: float = 100_000.0      # sanal hesap


@dataclass
class ReportConfig:
    out_dir: str = str(ROOT / "outputs")
    html_name: str = "pnl.html"
    refresh_seconds: int = 30     # canlı takipte sayfa kendini yeniler
    last_trades: int = 50
    display_timezone: str = "Europe/Istanbul"   # sayfadaki saatler


@dataclass
class DepthConfig:
    """GS market depth ekranını okuma (API yok; ekran görüntüsünden)."""
    layout_path: str = str(ROOT / "depth_layout.json")   # `python main.py depth-calibrate` yazar
    hz: float = 4.0                 # saniyede kaç kare
    levels: int = 8                 # her tarafta kaç seviye
    top_levels: int = 3             # yakın-dengesizlik için en iyi kaç seviye
    max_age_sec: int = 120          # bundan eski derinlik verisi kullanılmaz


@dataclass
class LiveConfig:
    source: str = "excel"           # excel (xlwings + BDP), blpapi, csv (test)
    ticker: str = "EURUSD Curncy"
    excel_book: str = "EURUSD_bloomberg.xlsx"
    excel_sheet: str = "Canli"
    poll_seconds: float = 1.0
    history_days: int = 5           # canlı başlarken özellikler için geriye bakış
    live_dir: str = str(ROOT / "data" / "live")


@dataclass
class Config:
    data: DataConfig = field(default_factory=DataConfig)
    features: FeatureConfig = field(default_factory=FeatureConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    broker: BrokerConfig = field(default_factory=BrokerConfig)
    report: ReportConfig = field(default_factory=ReportConfig)
    depth: DepthConfig = field(default_factory=DepthConfig)
    live: LiveConfig = field(default_factory=LiveConfig)

    def to_dict(self) -> dict:
        return asdict(self)


def load_config(path: str | None = None) -> Config:
    """Varsayılan ayarları yükler; `path` verilirse JSON'daki alanlarla üzerine yazar.

    Örnek config.json: {"strategy": {"entry_edge": 0.06, "daily_target_pips": 80}}
    """
    cfg = Config()
    if path:
        overrides = json.loads(Path(path).read_text())
        for section, values in overrides.items():
            sub = getattr(cfg, section)
            for k, v in values.items():
                if not hasattr(sub, k):
                    raise KeyError(f"Bilinmeyen ayar: {section}.{k}")
                setattr(sub, k, tuple(v) if isinstance(getattr(sub, k), tuple) else v)
    return cfg
