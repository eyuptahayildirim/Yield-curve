"""Tüm ayarlar tek yerde. settings.py içinden değiştirin."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

# TCMB takviminden (tcmb.gov.tr > Duyurular > Takvim). 2027'nin ikinci yarısı
# henüz açıklanmadı; açıklandığında buraya ekleyin.
PPK_DATES_DEFAULT = [
    "2026-01-22", "2026-03-12", "2026-04-22", "2026-06-11", "2026-07-23",
    "2026-09-10", "2026-10-22", "2026-12-10",
    "2027-01-21", "2027-03-18", "2027-04-22", "2027-06-10",
]


def fill_template(tpl: str, ident: str, pcs: str | None = None) -> str:
    """'{id}@{pcs} Corp' + YN434207 + BVAL -> 'YN434207@BVAL Corp'. {isin}, {id} ile aynıdır."""
    return tpl.replace("{id}", str(ident)).replace("{isin}", str(ident)).replace("{pcs}", pcs or "")


@dataclass
class Config:
    # ---------------------------------------------------------------- Bloomberg
    bbg_host: str = "localhost"
    bbg_port: int = 8194
    # Bloomberg kimlik kalıbı: {id} = BOND.xlsx'teki kimlik (ör. YN434207; BOND.xlsx yoksa ISIN),
    # {pcs} = fiyat kaynağı. Örnek: YN434207@BVAL Corp. ({isin} de {id} ile aynı yere yazılır.)
    # Çalışmazsa bbg.resolve_template bilinen diğer kalıpları dener.
    sec_template: str = "{id}@{pcs} Corp"
    sec_template_no_pcs: str = "{id} Corp"
    # Fiyat kontrol Excel'indeki BDP formüllerinin kimlik kalıbı (Excel'de B2 hücresi; oradan da değişir)
    excel_sec_template: str = "{id}@{pcs} Corp"
    # Çalışırken doldurulur: ISIN -> Bloomberg kimliği (BOND.xlsx). Elle doldurmayın.
    id_map: dict = field(default_factory=dict)
    # Fiyat kaynağı sırası (şelale). Her seri için sırayla bakılır: kaynağın LAST_UPDATE_DT'si
    # BUGÜN ve PX_LAST'ı doluysa o kaynak alınır; hiçbiri bugün güncellenmemişse SONUNCU
    # kaynak (BVAL) tarihine bakılmadan alınır.
    price_sources: tuple = ("ISL1", "BGN", "BVAL")
    # Kupon, vade gibi sabit bilgilerin çekildiği kaynak (fiyattan bağımsız)
    static_source: str = "BGN"
    # Eski ayar (tek kaynak). Doluysa şelale yerine yalnızca bu kaynak kullanılır.
    pricing_source: str | None = None
    # Modelin kullandığı fiyat: "last" = seçilen kaynağın PX_LAST'ı (Excel kontrolüyle aynı;
    # alış/satış yalnızca makas/ağırlık için), "mid" = alış-satış ortası
    price_field: str = "last"
    # Gecelik çıpa faizi (ör. TLREF) için Bloomberg tickerı — Terminal'de doğrulayın.
    # None ise eğrinin ilk segmenti de veriden tahmin edilir.
    anchor_ticker: str | None = "BISTTREF Index"
    anchor_field: str = "PX_LAST"

    # ---------------------------------------------------------------- evren
    exclude_isin_prefixes: tuple = ("TRD",)  # TRD = kira sertifikaları
    include_isin_prefixes: tuple = ("TRT", "TRB", "SYNTRT", "SYNTRB")  # yalnızca DİBS (TRT tahvil, TRB bono; SYN = sentetik deneme); () = filtre yok
    allowed_currencies: tuple = ("TRY",)  # Bloomberg CRNCY alanı; () = filtre yok
    curve_kinds: tuple = ("FIXED", "ZERO")
    min_days_to_maturity: int = 30  # vadesine bundan az kalan seri eğriye girmez (bayat fiyatla getiri patlar)

    # ---------------------------------------------------------------- veri temizliği (eğri öncesi)
    yield_floor: float = 0.0  # bu aralığın dışındaki getiriler (yıllık bileşik) veri hatası sayılır
    yield_cap: float = 1.5
    gross_screen_bp: float = 1500.0  # vadece en yakın komşularının medyanından bu kadar sapan baskı atılır
    screen_neighbors: int = 6
    benchmark_gross_bp: float = 300.0  # gösterge de olsa eğriden bu kadar sapan baskı atılır
    # Uyum kalitesi kapısı: bu eşikleri aşan gün "kötü" sayılır; spread istatistiklerine, z-skora,
    # backtest'e ve Kalman güncellemesine girmez (Geçmiş_Kalite sayfasında listelenir)
    fit_max_rmse_bp: float = 100.0
    fit_max_dev_bp: float = 2500.0  # sıfır faizlerin piyasa getirilerinin medyanından en büyük sapması
    resid_clip_bp: float = 1000.0  # spread geçmişinde bundan büyük sapmalar veri hatası sayılır
    # Valör: fiyat günü (hafta sonu/tatilde çalıştırma gününden sonraki ilk iş günü) + bu kadar iş günü.
    # Türkiye takvimi (tatiller.csv) kullanılır: cumartesi/pazar -> pazartesi, pazartesi tatilse salı.
    settle_lag_days: int = 1  # valör = fiyat günü + bu kadar iş günü (T+1 = 1, T+0 = 0)

    # ---------------------------------------------------------------- kotasyon kalitesi / ağırlık
    max_ba_bp_good: float = 40.0  # alış-satış makası bundan genişse "iyi kotasyon" sayılmaz
    ba_floor_bp: float = 3.0  # ağırlıkta alt sınır (1/max(makas, taban))
    last_only_ba_bp: float = 60.0  # sadece son fiyat varsa varsayılan makas
    min_real_ba_bp: float = 1.0  # makas bundan darsa (alış = satış) değerlenmiş fiyat sayılır
    zero_spread_ba_bp: float = 15.0  # değerlenmiş fiyatın varsayılan makası (ağırlık ve sinyal maliyeti)
    use_last_if_no_quote: bool = True
    volume_weight: float = 0.5  # 0 = hacim ağırlığı yok
    benchmark_isins: list = field(default_factory=list)  # boşsa hacme göre otomatik
    benchmark_mult: float = 5.0  # fiyatlama eğrisinde gösterge tahvil ağırlık çarpanı
    benchmark_buckets: tuple = (1.0, 3.0, 6.0, 50.0)  # otomatik seçim vade dilimleri (yıl; 1 yıldan kısa gösterge yok)
    benchmark_lookback_days: int = 20

    # ---------------------------------------------------------------- fiyatlama eğrisi (katman 1)
    ppk_dates: list = field(default_factory=lambda: list(PPK_DATES_DEFAULT))
    ppk_effective_lag_days: int = 1  # karar gününden kaç gün sonra geçerli
    knot_tenors: tuple = (0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 7.0, 10.0)
    min_knot_gap_after_steps: float = 0.25
    lam_step: float = 1e-3  # PPK basamağı büyüklüğü cezası (1. fark) — "değişim yok" önseli
    lam_step2: float = 5e-2  # basamak büyüklüklerinin değişimi cezası (2. fark) — testere dişini engeller
    lam_curv: float = 2e-3  # düğüm forward'larının eğrilik cezası
    robust_scale_bp: float = 15.0  # Huber ölçeği (bp): bundan büyük hatalar daha az ağırlık alır
    hard_outlier_bp: float = 75.0  # bundan büyük ve aşağıdaki MAD eşiğini aşan baskılar atılır
    hard_outlier_mad_k: float = 6.0
    # TLREF yumuşak çıpa: ilk segment (bugün -> ilk PPK) serbest; TLREF'ten sapması cezalandırılır.
    # Çok küçük tutulur: TLREF bazen politika faizini değil koridorun üstünü izler (haftalık repo kapalıyken)
    # ve ilk segmentte bono yokken güçlü çıpa farkı bir sonraki PPK'ya sahte indirim olarak yığar.
    # Bu ağırlıkla ilk segment, bono yoksa "sonraki PPK'da değişim yok" önseline göre belirlenir.
    lam_anchor: float = 1e-4
    # İlk segmentte vadesi dolan seri yoksa (PPK'lar arası günlerin çoğu) çıpa = TLREF + son ölçülen baz,
    # ağırlığı bu: segment gürültüye ya da bir sonraki PPK beklentisine kaymaz.
    lam_anchor_carry: float = 1e-2
    basis_ewma_alpha: float = 0.5  # ölçülen bazın güncellenme hızı (1 = yalnız son ölçüm)
    # Kuponsuz primi: bonolar (ve kuponsuz tahviller) eğriye göre ortak bir spread'le işlem görür
    # (bono primi). Eğri uyumunda tek bir parametre olarak tahmin edilir; bonolar kendi aralarında kıyaslanır.
    zero_premium: bool = True
    lam_zero_premium: float = 1e-6
    lam_zero_premium_tv: float = 1.0  # önceki günün primine bağ (büyüdükçe prim daha yavaş değişir)
    fwd_bounds: tuple = (0.0, 1.5)  # forward'ların (sürekli bileşik) izin verilen aralığı

    # ---------------------------------------------------------------- adil değer eğrisi (katman 2)
    # "smooth"  : PPK basamaklarını koruyan, göstergeye ekstra ağırlık vermeyen, daha pürüzsüz eğri
    # "svensson": klasik Svensson (PPK basamaklarını göremez; ön uçta sistematik sapma üretebilir)
    fair_value_model: str = "smooth"
    fv_knot_tenors: tuple = (1.0, 2.0, 3.0, 5.0, 7.0, 10.0)
    fv_lam_curv: float = 5e-2
    sv_fix_tau: bool = True  # istikrar için tau'ları sabitle
    sv_tau1: float = 1.0
    sv_tau2: float = 4.0
    sv_use_benchmark_mult: bool = False

    # ---------------------------------------------------------------- analitik
    spread_halflife_days: float = 10.0  # likit olmayan seri spread'i için EWMA yarı ömrü
    z_window: int = 60
    z_min_periods: int = 20
    krd_tenors: tuple = (0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0)
    carry_horizon_days: int = 30  # taşıma/kayma ufku (gün)
    funding_spread_bp: float = 0.0  # fonlama = TLREF + bu kadar bp (panelde Fonlama sayfasından da değişir)
    funding_rate_pct: float | None = None  # doluysa TLREF yerine bu sabit oran (basit, %)
    # TCMB politika faizi (bir hafta vadeli repo, %): grafiklerde çizgi, kısa uç bazı ve fonlama tabanı için.
    # PPK kararından sonra Ayarlar'dan güncelleyin.
    policy_rate_pct: float | None = 36.0

    # ---------------------------------------------------------------- eğri tahmini (panel > Eğri tahmini)
    # Modeller: RY (rastgele yürüyüş), VADELİ (bugünkü eğrinin ima ettiği), ORT (ortalamaya dönüş),
    # TIMESFM (Google TimesFM 2.5; 6_TimesFM_Kur.bat ile ayrı ortama kurulur). Geri testte rastgele
    # yürüyüşü en az tahmin_min_beceri_pct geçemeyen model seçilmez: beklenen eğri hareketi 0 alınır.
    tahmin_model: str = "otomatik"  # otomatik | RY | VADELİ | ORT | TIMESFM
    tahmin_min_beceri_pct: float = 3.0
    tahmin_bt_start: int = 60  # geri test kaçıncı günden başlar (öncesi ısınma)
    tahmin_bt_step: int = 2  # geri testte kaç günde bir başlangıç
    use_timesfm: bool = True  # kuruluysa kullan
    timesfm_python: str | None = None  # boşsa kurulum klasöründeki timesfm_env
    timesfm_model: str | None = None  # boşsa modeller/timesfm-2.5-200m-pytorch, o da yoksa Hugging Face
    timesfm_max_context: int = 512
    timesfm_timeout_s: int = 1200

    # ---------------------------------------------------------------- portföy (panel > Portföy)
    portfoy_islem_min_bp: float = 10.0  # takas önerisi için yarım makaslar sonrası en az yıllık kazanç (bp)
    portfoy_spread_donus: bool = True  # beklentiye spread'in yarı ömürle kapanmasını kat

    # ---------------------------------------------------------------- sinyal / backtest
    # Sinyal kaynağı: "pc" = gösterge (fiyatlama) eğrisine spread — hedge'lenebilir ölçü
    #                 "fv" = adil değer eğrisi sapması, "sv" = Svensson sapması
    # Gerçek veride hangisinin işe yaradığını backtest sayfası gösterir.
    signal_source: str = "pc"
    z_entry: float = 1.5
    z_exit: float = 0.25
    cost_mult: float = 1.0  # sapma >= cost_mult * makas olmalı
    max_hold_days: int = 20
    loo_every_n_days: int = 5
    loo_warmup_days: int = 30
    unc_mult: float = 1.0  # sinyal için avantaj >= unc_mult × eğri belirsizliği (Kalman bulutu) olmalı

    # ---------------------------------------------------------------- olay takvimi (TCMB alımları vb.)
    event_exclude_types: tuple = ("TCMB_ALIM", "HAZINE_GERI_ALIM")
    event_exclude_days: int = 0  # 0 = sadece olay günü; 1 = ertesi iş günü de eğriden çıkar
    event_signal_block: dict = field(default_factory=lambda: {"TCMB_ALIM": "SAT", "HAZINE_GERI_ALIM": "SAT"})
    event_signal_block_days: int = 5  # alımdan sonra kaç iş günü SAT sinyali engellenir
    auction_ba_bp: float = 6.0  # ihale getirisi gözlem olarak kullanılırken varsayılan "makas"
    free_float_power: float = 1.0  # ağırlık *= serbest_dolaşım ** bu

    # ---------------------------------------------------------------- bireysel yatırımcı vergisi
    # %0 uygulaması 31.12.2026'ya kadar alınan DİBS'ler için geçerli; uzatılmazsa 10 yapın.
    # Yaklaşık hesap: kupon ve itfa (100 - temiz fiyat) kazancı stopaja tabi. Vergi ekibiyle teyit edin.
    retail_withholding_pct: float = 0.0

    # ---------------------------------------------------------------- Kalman filtresi (dinamik bulut)
    use_kalman: bool = True
    kf_q_bp_day: float = 10.0  # forward'ların günlük süreç gürültüsü (bp, 1σ)
    kf_corr_len_years: float = 1.5  # süreç gürültüsünün vadeler arası korelasyon uzunluğu
    kf_jump_bp: float = 35.0  # PPK karar gününde ön uç forward'lara eklenen sıçrama belirsizliği (bp)
    kf_jump_horizon_years: float = 2.0  # sıçramanın etkilediği vade ufku
    kf_init_bp: float = 150.0  # başlangıç belirsizliği (eğri)
    kf_mean_q_bp_day: float = 0.5  # kalıcı spread (μ) günlük rastgele yürüyüş (bp)
    kf_dev_sd_bp: float = 8.0  # geçici sapmanın (d) durağan standart sapması (bp)
    kf_dev_halflife_days: float = 10.0  # geçici sapmanın yarı ömrü (iş günü)
    kf_spread_init_bp: float = 25.0  # yeni seri / başlangıç kalıcı spread belirsizliği (bp)
    kf_regime_bp: float = 15.0  # REJIM olayında kalıcı spread'lere eklenen belirsizlik (bp)
    kf_obs_floor_bp: float = 2.0  # gözlem gürültüsü alt sınırı (yarım makas ile)
    kf_use_last_only: bool = False  # sadece "son fiyat" olan (alış-satış yok) kotasyonları filtreye sok
    kf_last_only_bp: float = 30.0  # kullanılırsa gözlem gürültüsü
    kf_bench_sd_bp: float = 1.0  # gösterge spread'i ≈ 0 kısıtının toleransı
    kf_huber_k: float = 3.0  # standart inovasyon bunu aşarsa gözlem gürültüsü büyütülür
    kf_iters: int = 4  # yinelemeli EKF adımı
    kf_event_spread_bp: float = 25.0  # TCMB alımı olan seride spread'e eklenen sıçrama belirsizliği
    kf_anchor_sd_bp: float = 500.0  # TLREF sözde gözlemi: ilk segment ≈ TLREF ± bu (zayıf; bono verisi kazanır)
    kf_step_sd_bp: float = 300.0  # ardışık PPK basamakları arası değişim önseli (1σ)
    kf_step2_sd_bp: float = 150.0  # basamak değişimlerinin değişimi önseli: indir-artır-indir zikzağını engeller

    # ---------------------------------------------------------------- PPK senaryoları
    scn_surprises_bp: tuple = (-200, -100, -50, 0, 50, 100)  # bir sonraki PPK için sürpriz ızgarası
    scn_decay_years: float = 1.0  # son bilinen PPK sonrası sürprizin forward'lardaki sönümü

    def ppk_effective(self) -> list[pd.Timestamp]:
        return [pd.Timestamp(d) + pd.Timedelta(days=self.ppk_effective_lag_days) for d in self.ppk_dates]

    def sources(self) -> list:
        """Fiyat kaynağı şelalesi (sırayla)."""
        if self.pricing_source:
            return [self.pricing_source]
        return list(self.price_sources) if self.price_sources else []

    def ident(self, key: str) -> str:
        """Modelin anahtarından (ISIN) Bloomberg'e gönderilen kimlik (BOND.xlsx'teki ID)."""
        return self.id_map.get(key, key)

    def sec_id(self, key: str, pcs: str | None = None) -> str:
        """Bloomberg kimliği, ör. 'YN434207@BGN Corp'. pcs verilmezse sabit bilgi kaynağı (static_source)."""
        pcs = pcs or self.static_source or self.pricing_source
        if pcs:
            return fill_template(self.sec_template, self.ident(key), pcs)
        return fill_template(self.sec_template_no_pcs, self.ident(key))
