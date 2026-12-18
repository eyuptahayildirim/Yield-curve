# EURUSD algo

Bloomberg verisiyle eğitilen, **1 milyon EUR** büyüklükte long ya da short öneren, pozisyonu en fazla
birkaç saat taşıyan ve her öneride **giriş, stop loss ve take profit** veren gün içi model.
Şimdilik **sanal parayla** çalışır: öneriler sanal hesapta uygulanır, sonuç P&L sayfasında izlenir.
Hiçbir yere emir göndermez.

## Hızlı başlangıç

```bash
cd eurusd_algo
pip install -r requirements.txt
python main.py sample --days 40   # gerçek veri yokken sentetik veri
python main.py train              # modeli eğit
python main.py paper              # eğitimde görülmemiş dönemde sanal trade → outputs/pnl.html
```

`outputs/pnl.html` tarayıcıda açılır, 30 saniyede bir kendini yeniler.

## Gerçek veriyle (Bloomberg)

**Eğitim verisi.** Model 1 dakikalık barlarla karar verir ve 2 saatlik yönü tahmin eder. Bunun için
birkaç gün yetmez (birkaç günde sadece birkaç düzine bağımsız 2 saatlik örnek olur). Önerim:
son **3-6 ay 1 dakikalık bid ve ask** (Bloomberg 1 dk geçmişi yaklaşık 140 iş günü geriye gider).
İki yol:

1. **Excel:** `python main.py excel-template` → `bloomberg/EURUSD_bloomberg_sablon.xlsx`.
   Bid_1dk ve Ask_1dk sayfalarındaki BDH formülleri veriyi çeker. Değer olarak kaydedip `data/raw/` içine koy.
   DXY, US2Y, DE2Y, VOL1M sayfaları isteğe bağlı (faiz farkı ve dolar endeksi "makro" özelliğine girer).
2. **Python (blpapi), Terminal açık makinede:** `python main.py fetch --days 120` aynı veriyi doğrudan `data/raw/`'a yazar.
   Çekim artımlıdır: veri bir kez çekilip haftalık dosyalara kaydedilir, sonraki `fetch` sadece son kayıttan
   sonrasını ister. Düzenli çalıştırınca Bloomberg'in ~140 günlük sınırından uzun bir arşiv birikir.
   `--full` son `--days` günü baştan çeker.

Okunan her dosya `data/store/` içine de kaydedilir; `train`/`paper` her çalıştığında sadece yeni ya da değişmiş
dosyaları okur.

Sonra `python main.py check` (verinin doğru okunduğunu gösterir), `train`, `paper`.
Format ayrıntıları: [VERI_FORMATI.md](VERI_FORMATI.md).

**Canlı (sanal para).** En kolayı panelden: DİBS panelinde **EURUSD > Canlı trade** sayfası,
kaynak seçip **Trade başlat**. Sayfa günlük grafiği, açık pozisyonun giriş / kâr al / stop
çizgilerini ve 0'dan başlayan oturum P&L'ini gösterir. Komut satırından da çalışır:

```bash
python main.py live --source excel    # şablondaki "Canli" sayfası açıkken; BDP hücrelerini saniyede bir okur (xlwings)
python main.py live --source blpapi   # ya da doğrudan Bloomberg aboneliği (gerçek tick)
python main.py live --source replay   # prova: son günün verisini canlıymış gibi oynatır
```

Her dakika kapanışında öneri güncellenir (`outputs/oneri.json` ve sayfanın en üstündeki kart):
**AL / SAT / BEKLE / POZİSYONDA**, giriş, stop loss, take profit, en geç kapanış saati.
Gelen her kotasyon `data/live/` altına yazılır; bu da zamanla saniyelik eğitim verisi olur.
Panelden ya da `--yeni-oturum` ile başlatılınca P&L sıfırdan sayılır (eski oturum
`outputs/canli/arsiv/` altına alınır); bayrak olmadan komut satırından açılırsa sanal hesap kaldığı
yerden devam eder. Oturum durumu `outputs/canli/ekran/` altındaki en yeni `durum_*.json` dosyasındadır (panel bunu okur).
Stop ve kâr al her kotasyonda kontrol edilir, dakika sonunu beklemez.

## GS market depth ekranı (API yok)

GS tile'ı ekrandan okunur. 8 bid ve 8 ask seviyesinin likiditesi iki yolla ölçülür:
mavi çubukların yüksekliği (piksel sayma, her zaman çalışır) ve çubukların üstündeki
kümülatif miktar rakamları (OCR; Tesseract kuruluysa, tutarlı okunursa tercih edilir).
Bundan her an bir **alıcı/satıcı dengesizliği** çıkar ve modelin `imbalance` özelliğine girer.

```bash
pip install mss pytesseract           # + Windows için Tesseract kurulumu (UB Mannheim paketi), OCR isteğe bağlı
python main.py depth-calibrate --box SOL,ÜST,GENİŞLİK,YÜKSEKLİK   # tile'ın ekrandaki yeri (piksel)
#   → outputs/depth_kalibrasyon.png: kolonlar doğru oturmuş mu kontrol et
python main.py depth-capture          # saniyede 4 kare → data/depth/depth_YYYYMMDD.csv
```

`depth-capture` ile `live` aynı anda ayrı pencerelerde çalışır. Tile ekranda yer değiştirirse
kalibrasyonu yenile. Yüklenen fotoğrafta (telefonla çekilmiş, açılı) çubuk ölçümü doğru çalıştı;
OCR ise fotoğraftan okuyamadı, gerçek ekran görüntüsünde çok daha net olur. Ekran okumanın
platformun kullanım koşullarına uygun olduğunu GS tarafıyla teyit etmek iyi olur.

## Strateji ve risk (hepsi `algo/config.py` içinde)

| Ayar | Varsayılan | |
|---|---|---|
| İşlem büyüklüğü | 1.000.000 EUR | 1 pip ≈ 100 USD |
| Giriş eşiği | \|P(yukarı) − 0,5\| > 0,10 | |
| Stop loss | 1,0 × σ (12–35 pip) | σ = 1 dk oynaklık × √120 |
| Take profit | 1,8 × σ (20–70 pip), en az 1,5 × stop | |
| Breakeven | TP yolunun yarısında stop girişe çekilir | |
| Tutma süresi | 45 dk – 4 saat | |
| Günlük hedef | +100 pip → o gün yeni pozisyon yok | |
| Günlük zarar durdurma | −50 pip → pozisyon kapanır, o gün yeni pozisyon yok | |
| Günlük en fazla işlem | 6 | |
| İşlem saatleri | 06–20 UTC (09–23 İstanbul), cuma 20 UTC'de her şey kapanır | |

Ayarları dosyayı değiştirmeden denemek için: `python main.py paper --config ayar.json`
(ör. `{"strategy": {"entry_edge": 0.12, "daily_target_pips": 80}}`).

**Gerçekçi beklenti:** EURUSD'nin ortalama günlük aralığı son yıllarda kabaca 60–90 pip. Her gün
100 pip kâr, o günün hareketinin tamamından fazlasını yakalamak demek. Bu yüzden 100 pip burada bir
**üst sınır** (hedefe ulaşınca durur), ortalama beklenti değil. Sayfada "hedefe ulaşılan gün" sayısı
ve günlük ortalama pip ayrı gösterilir.

## Model

Piyasanın "inanç durumu" iki boyutlu karmaşık bir vektör (qubit). Her piyasa olayı (momentum,
ortalamadan sapma, volatilite şoku, spread, derinlik dengesizliği, makro) bu durumu kendi ekseninde
döndürür. Dönmeler olayların yaşandığı sırayla uygulanır; farklı eksenlerdeki dönmeler değişmeli
olmadığı için "A sonra B" ile "B sonra A" farklı olasılık verir (Kolmogorov dışı, girişim terimleri var).
P(yukarı) Born kuralıyla ölçülür.

Eğitim raporu üç modeli yan yana koyar:
- **lojistik:** aynı özellikler, sıra bilgisi yok.
- **sıralı lojistik:** aynı özellikler + hangi olayın önce geldiği (klasik olasılık).
- **kuantum:** yukarıdaki model.

Sıralı lojistik düz lojistiği geçiyorsa sıra bilgisi değerlidir; kuantum sıralı lojistiği de geçiyorsa
sıra etkisini kuantum yapı daha iyi açıklıyordur. Ayrıca **QQ eşitliği testi** (Wang & Busemeyer, PNAS 2014)
her olay çifti için sıra etkisinin kuantum projeksiyon modeliyle uyumlu olup olmadığını gösterir
(`algo/model/qq.py`). Piyasada olay sırası rastgele atanmadığı için "uyumlu" sonucu tek başına kanıt değildir;
klasik sentetik veride de birkaç çift bu sonucu verir, gerçek veriyi o tabloyla karşılaştır.

## Dosyalar

| Dosya | Görevi |
|---|---|
| `algo/config.py` | Tüm ayarlar |
| `algo/bloomberg.py` | blpapi geçmiş veri, canlı kaynaklar (Excel/blpapi), Excel şablonu |
| `algo/live.py` | Canlı döngü: kotasyon → 1 dk bar → öneri → sanal hesap → sayfa |
| `algo/depth/` | GS market depth ekran okuyucu (kalibrasyon, çubuk ölçümü, OCR, yakalama döngüsü) |
| `algo/data/` | Okuma (CSV/Excel/Parquet, Bloomberg sayfaları), 1 dk barlar, sentetik veri |
| `algo/features.py` | Özellikler ve olay sırası |
| `algo/model/` | Kuantum-biliş modeli, klasik karşılaştırmalar (düz ve sıralı lojistik), QQ testi, eğitim |
| `algo/trading/` | Strateji (öneri, SL/TP), risk, sanal broker, defter |
| `algo/reporting/` | P&L sayfası ve CSV'ler |
| `tests/test_core.py` | `python -m pytest tests` |
