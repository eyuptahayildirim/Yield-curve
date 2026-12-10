# DİBS getiri eğrisi — trading odaklı, iki katmanlı model

Bloomberg verisiyle nominal DİBS eğrisini kurar ve desk için şu çıktıları üretir:

1. **Fiyatlama/hedge eğrisi:** Gösterge tahvillere oturur. Kısa ucu PPK tarihlerinde basamak yapar.
2. **Eğri bulutu (Kalman filtresi):** Eğri tek bir çizgi değil, bir olasılık dağılımıdır. Her vade
   ve her seri için belirsizlik bandı verir: göstergede dar, veri boşluğunda ve bayat seride geniş.
   PPK günlerinde bulut genişler, karardan sonra daralır.
3. **Rich/cheap tablosu:** Her serinin spread'ini, z-skorunu, yarı ömrünü, makasını, bulut
   belirsizliğini, carry ve roll-down değerini gösterir. Sinyaller burada üretilir.
4. **Likit olmayan seri fiyatı:** Eğri + serinin kendi spread'i; %90 bant ile.
5. **Olay takvimi:** TCMB doğrudan alımları (APİ portföyü), Hazine geri alımları ve rejim
   değişiklikleri (ör. stopaj kararı) modele girer.
6. **PPK senaryoları:** Piyasanın ima ettiği karar olasılıkları, politika faizi yolu dağılımı ve
   her karar sonucu için seri bazında kâr/zarar.
7. **KRD/DV01:** 1 milyon TL nominal başına, vade dilimi bazında risk.

Bunlara ek olarak **backtest** ve **kalibrasyon** sayfaları var: fiyatlama hatası, sinyallerin
maliyet sonrası getirisi ve belirsizlik bantlarının gerçekte tutup tutmadığı.

## Kurulum

Gereksinim: **Python 3.9 veya üstü**. Anaconda 2022.05 (Python 3.9.12) ile gelen paket
sürümleriyle uçtan uca test edildi; o Anaconda'da ek paket kurmak gerekmez.

**Tek dosyayla (önerilen):** Depodaki `kurulum/` klasöründen iki dosyayı indirip aynı klasöre koyun:
`dibs_kurulum.py` ve `Kurulumu_Baslat.bat`. Sonra **`Kurulumu_Baslat.bat`** dosyasına çift tıklayın.
Bu dosya Anaconda'yı kendisi bulur, `conda activate` yapar ve kurulumu Anaconda'nın
`python.exe`'siyle çalıştırır. Elle çalıştırmak isterseniz:

```bat
call C:\Users\KULLANICI\Anaconda3\Library\bin\conda activate
"C:\Users\KULLANICI\Anaconda3\python.exe" dibs_kurulum.py
```

Kurulum dosyası yanına `Yield-curve` klasörünü açar; içine kodu, `data/` ve `output/`
klasörlerini ve Windows kısayollarını yazar. Python paketlerinden **yalnızca eksik ya da çok eski
olanları** kurar; Anaconda'da zaten kurulu paketlere dokunmaz. Daha önce bir kurulum Anaconda
paketlerini pip ile yükselttiyse bunu söyler ve eski sürümlere dönme komutunu verir (aynı uyarı
`5_Kontrol.bat` çıktısında da var). Bitince klasörü açar. Sonradan yeni sürümü aynı yere
kurarsanız düzenlediğiniz `settings.py`, `universe.csv`, `events.csv` ve `ppk_scenarios.csv`
korunur; yeni şablonlar yanlarına `.yeni` uzantısıyla konur. Kodda değişiklik yaptıktan sonra
kurulum dosyalarını `python tools/build_installer.py` ile yeniden üretin.

**Windows kısayolları** (klasörde çift tıklayın). Hepsi önce `_ortam.bat`'ı çağırır: o da
Anaconda'yı `conda activate` ile açar ve programı `python.exe`'nin tam yoluyla çalıştırır.
Kurulum, kendisini çalıştıran `python.exe`'nin yolunu `_ortam.bat` içindeki `PY_FIXED`
satırına yazar. Başka bir Python kullanmak isterseniz o satırı Not Defteri ile değiştirin.

| Dosya | Ne yapar |
|---|---|
| `1_Paketleri_Kur.bat` | Eksik Python paketlerini ve Bloomberg API'yi kurar (kurulu olanları yükseltmez) |
| `2_Deneme_Sentetik.bat` | Sentetik veriyle denemeyi çalıştırır, sonuç klasörünü açar |
| `3_Bloomberg_Gun_Sonu.bat` | Bloomberg gün sonu verisiyle eğriyi kurar, `output/` klasörünü açar |
| `4_Bloomberg_Canli.bat` | Bugünün satırını anlık kotasyonlarla kurar |
| `5_Kontrol.bat` | Kurulumu ve Bloomberg verisini kontrol eder (aşağıya bakın) |

**Elle:**

```bash
pip install -r requirements.txt
# Bloomberg API (sadece Terminal'in açık olduğu makinede gerekir):
pip install --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi
```

## Bloomberg ile ilk çalıştırma

1. **`universe.csv`** dosyasına her satıra bir ISIN yazın. TL cinsi Hazine kâğıtlarının tamamını
   koyabilirsiniz (örneğin Terminal'de `SRCH` ile listeleyip ISIN sütununu dışa aktarın).
   TÜFE'ye endeksli ve değişken faizli kâğıtlar otomatik olarak ayrılır. `TRD` önekli kira
   sertifikaları da dışarıda bırakılır.
2. **`settings.py`** dosyasında şu üç ayarı kontrol edin:
   - `pricing_source`: Bir DİBS açıp `ALLQ <GO>` ekranında hangi kaynağın dolu olduğuna bakın
     (BİST, banka kotasyonları, BGN...) ve kodunu yazın. Eğrinin kalitesini en çok bu ayar belirler.
   - `sec_template`: Excel'de `=BDP("/isin/TRT...@BGN","NAME")` çalışıyorsa varsayılan şablon doğrudur.
   - `anchor_ticker`: TLREF'in Bloomberg tickerını Terminal'de doğrulayıp yazın.
3. Çalıştırın:

```bash
python run_bloomberg.py            # gün sonu verisiyle (geçmiş + bugün)
python run_bloomberg.py --live     # bugünün satırı anlık BDP kotasyonlarıyla
python run_bloomberg.py --no-backtest   # hızlı: sadece bugünkü tablolar
```

Çekilen veri `data/` klasörüne CSV olarak kaydedilir. Aynı veriyle tekrar çalıştırmak için
`python run_csv.py --data data` kullanabilirsiniz. Bu klasör ve `output/` git'e eklenmez
(`.gitignore`): Bloomberg verisini depoya koymak veri lisansı açısından sorun olabilir.

## Elle tutulan iki dosya

**`events.csv` — olay takvimi.** TCMB doğrudan alım duyurularını (ISIN, kabul edilen net tutar,
ortalama bileşik getiri) buraya ekleyin. Şema ve örnekler dosyanın içinde:

```
date,isin,type,amount_mn,yield_pct,note
2026-12-03,TRT110930T36,TCMB_ALIM,305.6,,doğrudan alım
2027-01-01,,REJIM,,,stopaj değişikliği (isin boş = tüm seriler)
```

`type`: `TCMB_ALIM`, `HAZINE_GERI_ALIM`, `HAZINE_IHRAC`, `REJIM`. Etkileri:
- Alım günü seri eğri tahmininden çıkarılır; Merkez'in talebi eğriyi aşağı çekmez.
- İhale getirisi, o gün iyi kotasyonu olmayan seri için gözlem olarak kullanılır.
- Alımdan sonra `event_signal_block_days` iş günü boyunca o seride SAT sinyali engellenir.
- Birikmiş alım / tedavül → serbest dolaşım oranı; kotasyon ağırlığı buna göre düşer.
- `REJIM` olayından sonra spread geçmişi ve z-skor istatistikleri sıfırdan başlar.

**`ppk_scenarios.csv` — desk'in PPK görüşü (isteğe bağlı).** Her toplantı için olası kararlar ve
olasılıkları. Dosya boşsa bir sonraki toplantı için sürpriz ızgarası (−200…+100 bp) kullanılır.

## Çalışıyor mu, veri doğru mu? (kontrol)

```bash
python kontrol.py              # Bloomberg'e bağlanıp kontrol eder (Windows: 5_Kontrol.bat)
python kontrol.py --csv data   # daha önce çekilmiş veriyi Bloomberg'siz kontrol eder
```

Sonuç ekrana yazılır ve `output/kontrol_<tarih>.xlsx` dosyasına kaydedilir. Her satır
OK, UYARI ya da HATA olarak işaretlenir. Kontrol edilenler:

1. Python, paketler ve Bloomberg API kurulu mu.
2. Bloomberg'e bağlanılıyor mu; `universe.csv`'deki her ISIN tanınıyor mu.
3. Her seride tür, kupon, vade, alış/satış/son fiyat; bozuk (alış > satış), olağandışı ya da
   bayat fiyatlar.
4. Modelin hesabı Bloomberg'in hesabıyla, aynı valörde karşılaştırılır:
   - **İşlemiş faiz** tutmuyorsa kupon takvimi ya da valör yanlıştır.
   - **Getiri** farkı bütün serilerde aynıysa bu yalnızca bileşik/basit getiri farkıdır ve sorun
     değildir. Tek bir seride farklıysa o serinin fiyatı ya da kuponu yanlıştır.
   - **Valör** Bloomberg'den farklıysa araç doğru `settle_lag_days` değerini söyler.
5. Çıpa (TLREF) tickerı veri döndürüyor mu.
6. Son 30 günde her serinin kaç gün iki yönlü kotasyonu var.
7. Bugünkü verilerle eğri kurulur ve eğriden 50 bp'den fazla sapan seriler listelenir. Bu çoğu
   zaman yanlış fiyat kaynağı, bayat fiyat ya da yanlış ISIN demektir.

**Elle çapraz kontrol** (ilk kurulumda 2–3 seri için önerilir): Terminal'de seriyi açın
(`<ISIN> Govt <GO>`). `ALLQ` ekranındaki alış/satışı rapordaki `RichCheap` sayfasıyla, `DES`
ekranındaki kupon ve vadeyi kontrol raporuyla, `YAS` ekranındaki getiriyi raporla karşılaştırın.

**Günlük raporda bakılacaklar:** `Özet` sayfasındaki fiyatlama eğrisi hatası (RMSE) birkaç bp
olmalı; 15 bp'yi aşıyorsa veriye bakın. `BT_Kalibrasyon` sayfasındaki kapsama oranları nominale
yakın olmalı. `PPK_ima` sayfasındaki ima edilen kararlar piyasa beklentileriyle uyumlu olmalı.

## Bloomberg'siz deneme

```bash
python demo_synthetic.py
```

Bu komut **sentetik** (gerçek olmayan) bir piyasa üretir, modeli uçtan uca çalıştırır ve modelin
bilinen doğru değerleri ne kadar geri bulduğunu `output_synthetic/dogrulama_SENTETIK.txt`
dosyasına yazar.

## Excel çıktısı (`output/dibs_egri_<tarih>.xlsx`)

| Sayfa | İçerik |
|---|---|
| Özet | Uyum hatası (RMSE), göstergeler, çıpa faizi, sinyal sayısı, notlar |
| RichCheap | Her seri için piyasa, alış/satış, makas, **gösterge_spread** ve **adil_sapma** (bp, z, avantaj, yarı ömür), sinyal, carry/roll (bp ve 1 milyon TL başına TL) |
| LikitOlmayan | Son iyi kotasyon tarihi, spread tahmini, adil getiri, adil temiz fiyat, ±bp bant, bugünkü piyasa−adil farkı |
| KRD_DV01 | 0.25Y … 10Y vade dilimi DV01 (TL / 1 milyon nominal / +1bp) |
| Eğri | Sıfır, par ve forward faizler (fiyatlama, adil değer, Svensson) |
| Belirsizlik_Eğri | Kalman bulutu: her vadede sıfır ve forward faiz, 1σ ve %5–%95 bandı |
| PPK_ima | Her toplantı için ima edilen gecelik faiz değişimi ± belirsizlik |
| PPK_Olasılık, PPK_Yol_Dağılımı | Desk olasılıkları ile piyasanın ima ettiği olasılıklar; kümülatif faiz yolu dağılımı |
| PPK_KZ_<tarih> | Bir sonraki toplantının her sonucu için seri bazında K/Z (TL / 1 milyon nominal) |
| Olaylar, Olay_Birikim | Olay listesi; seri bazında birikmiş TCMB alımı ve serbest dolaşım oranı |
| Geçmiş_Eğri | Günlük 3A/1Y/2Y/5Y/10Y sıfır faizleri ve uyum hataları |
| BT_Fiyatlama | Bir-dışarıda testi: Kalman / statik model / sadece eğri / bayat fiyat hatası |
| BT_Kalibrasyon | Bir gün önceden tahmin bantlarının gerçekleşen kapsama oranı (%50/%68/%90/%95) |
| BT_Sinyal_* | Sinyal kaynaklarının (olay filtreli/filtresiz) karşılaştırması, seri bazında sonuçlar, duyarlılık, işlem listesi |

Grafikler: `dibs_egri_<tarih>.png` (eğri, PPK yolu, rich/cheap), `dibs_bulut_<tarih>.png`
(eğri bulutu), `dibs_egri_gecmis_<tarih>.png` (geçmiş).

## Model

**Katman 1: Fiyatlama eğrisi.** Bu eğri, anlık forward faizi f(t) üzerinden kurulur. f(t) üç
bölümden oluşur:
- `[0, ilk PPK)` aralığı TLREF'e sabitlenir.
- PPK tarihleri arasında f(t) sabit kalır, toplantı günlerinde basamak yapar.
- Son bilinen PPK'dan sonra düğümler arasında doğrusal ilerler.

Hedef, duration ile ölçeklenmiş fiyat hatasını (≈ getiri bp) en aza indirmek. Ağırlık
1/makas ve hacimle belirlenir; gösterge tahvillerin ağırlığı ×5'tir. Huber tipi sağlam kayıp
kullanılır ve aşırı uç baskılar atılır. Üç ceza terimi var: basamak büyüklüğü, basamakların
değişimi (testere dişi oluşmasın diye) ve düğüm eğriliği.

**Katman 2: Adil değer eğrisi.** Aynı PPK-basamaklı yapıyı kullanır, ama gösterge çarpanı
yoktur, düğüm sayısı daha azdır ve eğri daha pürüzsüzdür. Klasik Svensson eğrisi de
karşılaştırma için her gün hesaplanır.

**Katman 3: Kalman bulutu.** Durum vektörü üç parçadan oluşur: eğri parametreleri, her serinin
kalıcı spread'i (kıtlık, likidite, vergi gibi yavaş değişen etkiler) ve geçici sapması (ortalamaya
dönen kısım). Her gün iki adım atılır:
- **Tahmin:** Dünkü bulut bugüne taşınır ve süreç gürültüsü kadar genişler. PPK karar gününde ön
  uca ek sıçrama belirsizliği eklenir; TCMB alımı olan serinin spread belirsizliği büyütülür.
- **Güncelleme:** Bugünkü kotasyonlar bulutu daraltır. Kötü kotasyonlar Huber yöntemiyle
  ağırlıksızlaştırılır. Gösterge spread'leri sıfıra bağlanır, yani eğri göstergelerden geçer.

Bantların gerçekte tutup tutmadığı, her gün bir gün önceden yapılan tahminlerle ölçülür
(`BT_Kalibrasyon`). Raporlanan bantlar bu ölçümle otomatik ölçeklenir. Ayarlar `config.py`'de
`kf_` ile başlar.

**Likit olmayan fiyat.** İki tahmin yan yana verilir: (a) eğri + EWMA(serinin göstergeye spread'i),
(b) Kalman adil değeri ve %90 bandı. Kalman bandı eğri ve spread belirsizliğini ayrı ayrı gösterir.

**Sinyal.** `|z| ≥ z_entry`, `|avantaj| ≥ cost_mult × makas` ve `|avantaj| ≥ unc_mult × bulut_σ`
koşulları birlikte sağlanmalı. Yani bulutun geniş olduğu vadede küçük bir sapma sinyal sayılmaz.
Varsayılan kaynak `pc`, yani gösterge eğrisine spread. Bu, hedge'lenebilir bir ölçüdür. Diğer
kaynakları `settings.py` dosyasındaki `signal_source` ayarıyla seçebilirsiniz.

**Backtest getirisi.** Getiri, sinyal modeline göre değil, gösterge eğrisine spread'in
değişimine göre ölçülür. Böylece bir modelin kendi hatasının ortalamaya dönmesi kâr gibi görünmez.

**Getiri konvansiyonu.** Getiriler yıllık bileşik ve ACT/365 bazındadır. Kendi içinde
tutarlıdır, ama Bloomberg `YLD_YTM` alanlarıyla birebir aynı olmayabilir.

**Valör.** `settle_lag_days` ayarı, kullandığınız fiyat kaynağının valörüyle (T+0 ya da T+1)
aynı olmalı. Uyuşmazsa işlemiş faiz yanlış hesaplanır. Kısa vadeli kuponlu tahvillerde bu hata
onlarca baz puanlık sahte bir spread olarak görünür.

**PPK senaryoları.** Piyasanın ima ettiği olasılıklar, desk olasılıklarını en az değiştirerek
eğrinin ima ettiği ortalamayı tutturacak şekilde hesaplanır (iki sonuçlu toplantıda
p = (m − b)/(a − b)). Eğrideki ima edilen değişim vade primi de içerir; olasılıklar yaklaşık
yorumlanmalıdır.

**Bireysel vergi.** `retail_withholding_pct` ile vergi sonrası getiri kolonu hesaplanır (yaklaşık:
kupon ve itfa kazancı stopajlı). Bankalar arası fiyatı bankalar belirlediği için eğri vergi
öncesi kurulur.

## Sentetik testte görülenler

Bunlar gerçek piyasa sonuçları değil, kodun doğru çalıştığını gösteren kontrollerdir
(`python demo_synthetic.py`).

- **Kotasyonu yokmuş gibi fiyatlama (MAE):** Kalman 5,5 bp, statik model 9,5 bp, bayat fiyat
  13,7 bp. Son kotasyonu 10 günden eski serilerde: Kalman 6,0 bp, bayat fiyat 34,8 bp.
- **Bulut kalibrasyonu:** Gerçek getiri, %90 bandın içinde zamanın %93'ünde kaldı. Bugün
  kotasyonu olmayan serilerde de oran aynı. Bantlar hafif temkinli.
- **Sinyaller:** Maliyet sonrasında yalnızca gösterge-spread kaynağı pozitif (+1,6 bp/işlem).
  Svensson tabanlı sinyaller, PPK basamaklarını göremediği için zarar ediyor.
- **Olay filtresi:** Sentetik piyasada TCMB alımının etkisi birkaç günde söndüğü için SAT
  engelinin katkısı sınırlı çıktı. Gerçek veride Merkez aynı seriyi tekrar tekrar alıyorsa
  sonuç farklı olabilir; `BT_Sinyal_Kaynaklar` sayfasında `pc` ile `pc+olay` satırlarını kıyaslayın.
- **Uzun uç:** 10 yıllık tahvilde likidite azsa eğrinin uzun ucu oynaklaşıyor. Gerçek veride bu
  bölgedeki göstergeyi `benchmark_isins` ile elle sabitlemek faydalı olabilir.

## Bilinen sınırlamalar ve sıradaki adımlar

- Türkiye resmi tatilleri valör hesabına dahil değil. Hesap yalnızca hafta sonunu atlıyor.
- TCMB alım duyuruları `events.csv`'ye elle girilir; haber akışından otomatik çekme henüz yok.
- Kalman ayarları sentetik veride kalibre edildi. Gerçek veride `BT_Kalibrasyon` sayfasındaki
  kapsama oranları nominalden belirgin saparsa `kf_q_bp_day` ve `kf_dev_sd_bp` ayarlanmalı.
- TÜFE'ye ve TLREF'e endeksli kâğıtlar için ayrı eğri henüz yok. Şu an sadece eğriden ayrılıyorlar.
- İhale takvimi etkisi (yeniden ihraç öncesi ucuzlama) henüz bir değişken olarak eklenmedi.
- 2027'nin ikinci yarısının PPK tarihleri açıklandığında `dibs_curve/config.py` içindeki
  `PPK_DATES_DEFAULT` listesine eklenmeli.
- Duyarlılık tablosundaki en iyi hücreyi seçmek geçmişe aşırı uyum riski taşır. Parametreleri
  ileriye dönük (out-of-sample) olarak test edin.
