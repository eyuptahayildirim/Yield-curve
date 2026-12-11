# DİBS getiri eğrisi — trading odaklı, iki katmanlı model

Bloomberg verisiyle nominal DİBS eğrisini kurar ve desk için şu çıktıları üretir:

1. **Fiyatlama/hedge eğrisi:** Gösterge tahvillere oturur; kısa ucu PPK tarihlerinde basamak yapar.
2. **Eğri bulutu (Kalman filtresi):** Her vade ve seri için belirsizlik bandı: göstergede dar,
   veri boşluğunda ve bayat seride geniş; PPK günlerinde genişler, karardan sonra daralır.
3. **Rich/cheap tablosu:** Spread, z-skor, yarı ömür, makas, belirsizlik, carry ve roll-down; sinyaller.
4. **Likit olmayan seri fiyatı:** Eğri + serinin kendi spread'i, %90 bantla.
5. **Olay takvimi:** TCMB doğrudan alımları (APİ portföyü), Hazine geri alımları, rejim değişiklikleri.
6. **PPK senaryoları:** İma edilen karar olasılıkları, faiz yolu dağılımı, sonuç başına seri K/Z.
7. **KRD/DV01:** 1 milyon TL nominal başına, vade dilimi bazında risk.
8. **Fiyat kontrol Excel'i:** Python'un çektiği fiyatları, aynı kuralı uygulayan Bloomberg BDP
   formülleriyle satır satır karşılaştırır.

Ayrıca **backtest** ve **kalibrasyon** sayfaları: fiyatlama hatası, sinyallerin maliyet sonrası
getirisi, belirsizlik bantlarının gerçekte tutup tutmadığı.

---

## 1. Kurulum (adım adım)

Gereksinim: Windows, **Anaconda** (Python 3.9 veya üstü; Anaconda 2022.05 / Python 3.9.12 ile
test edildi) ve fiyat çekmek için Bloomberg Terminal'in açık olduğu bilgisayar.

**Adım 1 — İki dosyayı indirin.** Bu depodaki `kurulum/` klasöründen:

- `Kurulumu_Baslat.bat`
- `dibs_kurulum.py`

(GitHub'da dosyayı açıp sağ üstteki **Download raw file** düğmesiyle.) İkisini **aynı klasöre**
koyun, örneğin `C:\Users\KULLANICI\Desktop\DIBS`.

**Adım 2 — `Kurulumu_Baslat.bat` dosyasına çift tıklayın.** Bu dosya sizin `.bat`
dosyalarınızla aynı yöntemi kullanır: Anaconda'yı bulur, `conda activate` yapar ve kurulumu
Anaconda'nın `python.exe`'siyle çalıştırır. Kurulum sırasıyla şunları sorar/yapar:

1. **Kurulum klasörü:** Enter'a basarsanız yanına `Yield-curve` klasörü açılır.
2. **Dosyalar** yazılır; `data/` ve `output/` klasörleri açılır.
3. **Python paketleri:** Yalnızca eksik ya da çok eski olanlar kurulur. Anaconda 2022.05'te
   hepsi zaten var; pip hiç çalışmaz, Anaconda paketlerinize dokunulmaz.
4. **Bloomberg API (blpapi):** Kurulu değilse kurmayı önerir (Terminal'in olduğu makinede gerekli).
5. **`Fiyat_Kontrol.xlsx`** şablonu üretilir.
6. **Deneme:** İsterseniz sentetik veriyle (Bloomberg'siz) bir deneme çalışır (~1 dakika).
7. Bitince klasör açılır.

Elle çalıştırmak isterseniz (aynı şey):

```bat
call C:\Users\KULLANICI\Anaconda3\Library\bin\conda activate
"C:\Users\KULLANICI\Anaconda3\python.exe" dibs_kurulum.py
```

**Adım 3 — Klasördeki kısayollar.** Hepsine çift tıklanır. Her biri önce `_ortam.bat`'ı
çağırır (Anaconda + `conda activate`), sonra programı `python.exe`'nin tam yoluyla çalıştırır.

| Dosya | Ne yapar | Ne zaman |
|---|---|---|
| **`0_Panel.bat`** | **Paneli açar (tarayıcıda): her şey buradan — bkz. bölüm 3** | **Her gün** |
| `1_Paketleri_Kur.bat` | Eksik Python paketlerini ve blpapi'yi kurar (kurulu olanları yükseltmez) | Kurulumda paket hatası olduysa |
| `2_Deneme_Sentetik.bat` | Bloomberg'siz deneme, `output_synthetic/` açılır | Kurulumdan sonra bir kez |
| `3_Bloomberg_Gun_Sonu.bat` | Bloomberg'den çeker, eğriyi ve raporları üretir, `output/` açılır | Her gün |
| `4_Fiyat_Kontrol.bat` | Yalnızca bugünün fiyatlarını çeker, fiyat kontrol Excel'ini yazar (hızlı) | Fiyatlardan şüphelendiğinizde |
| `5_Kontrol.bat` | Kurulumu, Bloomberg bağlantısını ve veriyi kontrol eder | İlk kurulumda ve sorun olduğunda |

**Güncelleme:** Yeni sürümün iki dosyasını indirip aynı şekilde aynı klasöre kurun. Sizin
değiştirdiğiniz `settings.py`, `universe.csv`, `events.csv`, `ppk_scenarios.csv` ve
`Fiyat_Kontrol.xlsx` korunur; `BOND.xlsx`'e hiç dokunulmaz; yeni şablonlar yanlarına `.yeni` uzantısıyla konur (hiç
değiştirmediğiniz dosyalar yeni sürümle güncellenir).

**Sorun giderme**

- *"Python (Anaconda) bulunamadı"*: `_ortam.bat`'ı Not Defteri ile açın ve `PY_FIXED` satırına
  `python.exe`'nin yolunu yazın: `set "PY_FIXED=C:\Users\KULLANICI\Anaconda3\python.exe"`.
  (Kurulum bu satırı zaten kendisi doldurur.)
- *blpapi kurulamadı*: Şirket proxy'si engelliyor olabilir; BT ekibinden
  `pip install --index-url=https://blpapi.bloomberg.com/repository/releases/python/simple/ blpapi`
  komutunu çalıştırmalarını isteyin.
- *Kontrolde "Anaconda paketleri pip ile değiştirilmiş" uyarısı*: Eski bir kurulum numpy/pandas'ı
  yükseltmiş demektir. Diğer programlarınız çalışıyorsa sorun yok; bozulduysa uyarıdaki komutla
  Anaconda'nın sürümlerine dönün.

---

## 2. İlk ayarlar (bir kez)

1. **`BOND.xlsx`** — kurulum klasörüne koyun. İlk sayfanın **A sütunu** Bloomberg kimlikleri
   (ör. `YN434207`), **A1 başlık**. Diğer sütunlara dokunulmaz. Program her kâğıdı bu kimlikle
   çeker: `YN434207@ISL1 Corp`, `YN434207@BGN Corp`, `YN434207@BVAL Corp`; ISIN'i Bloomberg'in
   `ID_ISIN` alanından kendisi bulur (`events.csv` ISIN'le tutulmaya devam eder). TÜFE'li,
   değişken faizli ve kira sertifikaları otomatik ayrılır. BOND.xlsx yoksa `universe.csv`'deki
   ISIN'ler kullanılır. Program çalışırken BOND.xlsx Excel'de açık olmasın.
2. **`settings.py`** (Not Defteri ile):
   - `sec_template` — Bloomberg kimlik kalıbı, varsayılan `"{id}@{pcs} Corp"` (`{id}` = BOND.xlsx'teki
     kimlik, `{pcs}` = kaynak), yani `=BDP("YN434207@BVAL Corp";"LAST_UPDATE_DT")` ile aynı. Tanınmazsa
     program diğer kalıpları kendisi dener, çalışanı kullanır ve ekrana `NOT: ... sec_template="..."`
     yazar; o zaman buraya onu yazın.
   - `price_sources` — fiyat kaynağı sırası, varsayılan `("ISL1", "BGN", "BVAL")` (bkz. bölüm 4).
   - `anchor_ticker` — gecelik çıpa, varsayılan `"BISTTREF Index"` (BIST TLREF).
   - `excel_sec_template` — fiyat kontrol Excel'indeki BDP kimlik kalıbı, varsayılan da
     `"{id}@{pcs} Corp"`. Excel'de B2 hücresinden de değiştirilebilir.
   - `settle_lag_days` — valör; `5_Kontrol.bat` Bloomberg'le aynı değilse doğru değeri söyler.
3. **`5_Kontrol.bat`** çalıştırın. `HATA` satırı kalmayana kadar düzeltin (bölüm 5).

---

## 3. Günlük kullanım: panel (`0_Panel.bat`)

`0_Panel.bat`'a çift tıklayın; tarayıcıda panel açılır (yalnızca bu bilgisayardan erişilir, internet
gerekmez). Siyah pencere açık kaldıkça panel çalışır; kapatınca panel de kapanır.

**Her gün:**

1. Bloomberg Terminal açık ve oturum açık olsun.
2. TCMB doğrudan alım ya da Hazine geri alım duyurusu olduysa **Olaylar** sayfasından ekleyin.
3. Sağ üstten **Bloomberg: eğri + rapor (tam)** seçip **▶ Çalıştır**'a basın (gün içinde hızlı
   güncelleme için "hızlı"). Log **Çalıştır ve log** sayfasında canlı akar; bitince sonuçlar yenilenir.
4. Sonuçlar:
   - **Genel bakış:** tarih, RMSE, TLREF, kısa uç bazı, sinyal sayısı, bugünkü uyum; eğri grafiği
     (piyasa noktaları, model getirileri, Kalman %90 bandı), fiyat kaynakları, sinyaller, PPK yolu.
   - **Eğri ve bulut:** eğri, gecelik forward ve PPK basamakları, vadeye göre belirsizlik, geçmiş.
   - **Rich / cheap:** sıralanabilir, aranabilir tablo ve grafik; yalnızca sinyaller / iyi kotasyon filtresi.
   - **Likit olmayan:** bugün kotasyonu olmayan ya da bayat serilerin adil fiyatı ve %90 bandı.
   - **PPK:** ima edilen değişimler, senaryo K/Z; **PPK tarihleri ve desk senaryoları burada düzenlenir.**
   - **Fiyat kaynakları:** her kâğıt için ISL1/BGN/BVAL son güncelleme ve fiyatı, seçilen kaynak ve neden.
   - **Veri kalitesi:** kötü uyumlu günler, ayıklanan veri hataları, kısa uç bazının geçmişi.
5. Excel raporu ve fiyat kontrol Excel'i **Çıktılar** sayfasından indirilir (dosyalar `output/` klasöründe).

**Girdiler (panelden):**

| Sayfa | Dosya | Ne |
|---|---|---|
| Kâğıt listesi | `BOND.xlsx` | Kimlik ekle/sil, toplu yapıştır; diğer sütunlarınız korunur, eski dosya `BOND.yedek.xlsx` |
| Olaylar | `events.csv` | TCMB alımı, Hazine geri alımı/ihracı, rejim değişikliği |
| PPK | ayarlar + `ppk_scenarios.csv` | PPK karar tarihleri; desk senaryoları (karar, olasılık) |
| Ayarlar | `ayarlar.json` | Göstergeler, geçmiş gün sayısı, valör, kaynak sırası, kimlik kalıbı, TLREF tickerı, veri temizliği eşikleri, sinyal eşikleri |

Panelde yapılan ayarlar `ayarlar.json`'a yazılır ve `settings.py`'nin üstüne uygulanır;
`settings.py`'ye elle dokunmak gerekmez. Bir alanı "varsayılana dön" ile `settings.py` değerine
geri alabilirsiniz. Değişiklikler bir sonraki çalıştırmada geçerli olur.

Panel olmadan da çalışır: `3_Bloomberg_Gun_Sonu.bat`, `4_Fiyat_Kontrol.bat`, `5_Kontrol.bat` aynı
işleri yapar. Çekilen veri `data/` klasörüne CSV olarak kaydedilir (`fiyat_secimi_<tarih>.csv` dahil).
Bu klasör ve `output/` git'e eklenmez: Bloomberg verisini depoya koymak veri lisansı açısından sorun
olabilir.

---

## 4. Fiyatlar nasıl seçiliyor: ISL1 → BGN → BVAL

Her kâğıt için, Excel'deki `=BDP("YN434207@ISL1 Corp";"LAST_UPDATE_DT")` mantığıyla:

1. **ISL1**'in `LAST_UPDATE_DT`'si **bugün** ve `PX_LAST`'ı doluysa → ISL1 fiyatı.
2. ISL1'in tarihi bugünden eskiyse: **BGN**'in `LAST_UPDATE_DT`'si bugün ve `PX_LAST`'ı doluysa → BGN fiyatı.
3. BGN'in tarihi de bugünden eskiyse → **BVAL** fiyatı (tarihine bakılmaz).
4. BVAL da boşsa: ISL1/BGN'de eski fiyat varsa **`BAYAT`**, hiç fiyat yoksa **`YOK`**.

**BAYAT seriler ne olur?** Bugünkü eğriye girmezler: haftalar önceki bir fiyatı bugünün fiyatı
gibi kullanmak eğriyi bozar. Eski fiyatları geçmişte kendi tarihlerinde durur; model bu
geçmişten ve eğriden serinin bugünkü **adil fiyatını ve %90 bandını** hesaplar: ana raporun
`LikitOlmayan` sayfası (son iyi kotasyon tarihi, spread tahmini, adil getiri, adil temiz fiyat,
bant). Yani bayat seriler için yapmanız gereken bir şey yok; fiyatlarını oradan okuyun.
BVAL'in neden boş olduğunu kontrol Excel'indeki BVAL hücresi (`#N/A Field Not Applicable` gibi)
ve `Python_Detay` sayfasının `neden` sütunu söyler. Mesaj yetki/abonelik hatasıysa program bunu
ayrıca uyarır; o durumda BVAL erişimi için Bloomberg temsilcinize sorun.

Fiyat = seçilen kaynağın `PX_LAST`'ı; kaynak `PX_LAST` yayımlamıyorsa (bazı kaynaklar, ör. BVAL
bazı serilerde, yalnızca alış/orta/satış verir) `PX_MID`. Alış/satış aynı kaynaktan alınır ve
yalnızca makas/ağırlık için kullanılır. Kaynak sırası `settings.py > price_sources`'tan değiştirilebilir.

**Geçmiş günler** (z-skor, backtest için) BDH ile aynı sırayla seçilir. Geçmişte
`LAST_UPDATE_DT` olmadığından bir kaynağın o günkü fiyatı şu durumda "güncellenmemiş" sayılır:
o gün için fiyat yok, ya da fiyat/alış/satış bir önceki günle aynı ve hacim yok (taşınmış fiyat).

**Fiyat kontrol Excel'i** (`output/fiyat_kontrol_<tarih>.xlsx`, `3_` ve `4_` ile üretilir).
Bloomberg açıkken Excel'de açın. Her satırda:

| Sütunlar | İçerik |
|---|---|
| Kimlik, ISIN, Ad | BOND.xlsx'teki kimlik; ISIN ve ad `BDP` ile (`ID_ISIN`, `NAME`) |
| ISL1 / BGN / BVAL: kimlik, son güncelleme, PX_LAST, PX_MID | Kimlik B2'deki kalıptan (ör. `YN434207@BVAL Corp`); diğerleri canlı `BDP` formülleri |
| Excel'in seçimi: kaynak, fiyat, fiyat tarihi | Yukarıdaki kural, Excel formülüyle (`EĞER`/`BUGÜN`) |
| Python'un seçimi: kaynak, fiyat, fiyat tarihi | Programın çektiği ve modelde kullandığı değerler |
| fark, durum | `AYNI` (yeşil) / `BAYAT`, `YOK` (sarı) / `KAYNAK FARKLI`, `FİYAT FARKLI` (kırmızı) |

Python verisi çekildikten sonra ISL1'de yeni işlem olduysa küçük fiyat farkı normaldir; dosyayı
aynı gün açın. `Python_Detay` sayfasında Python'un her kaynaktan gördüğü değerler ve seçim nedeni
("ISL1 son güncelleme 08.12.2026; BGN bugün güncellenmiş") var.

**`Fiyat_Kontrol.xlsx`** (kurulum klasöründe) aynı formüllerin şablonudur; BOND.xlsx'teki kimliklerle
dolu gelir, A sütununa başka kimlik de yazabilirsiniz. `settings.py`'de `sec_template`'i
değiştirirseniz şablonu yeniden üretin: `python fiyat_kontrol.py --sablon --uzerine-yaz`.

**Kimlik biçimi (B2 hücresi):** Bütün BDP formülleri kimliği B2'deki kalıptan kurar, varsayılan
`{id}@{pcs} Corp`. Her kaynağın "kimlik" sütununda oluşan metin görünür (ör. `YN434207@BVAL Corp`).
Excel'inizde başka bir biçim çalışıyorsa yalnızca B2'yi değiştirin; bütün sayfa ona göre çeker.

Formüller `#NAME?` gösterirse: Bloomberg sekmesi → **Refresh Workbooks**. Düzelmezse `Ctrl+H` →
Aranan `=`, Yeni değer `=` → **Tümünü Değiştir** (formüller Excel'e yeniden yazılır, BDP tanınır).

---

## 4b. Veri temizliği, kısa uç ve göstergeler

- **Vadesine 30 günden az kalan** seri eğriye girmez (bayat fiyatla getirisi patlar).
- **Kaba veri hatası:** getirisi makul aralık dışında (%0–150) ya da vadece en yakın 6 serinin
  medyanından 1500 bp'den fazla sapan fiyat o gün atılır; seri "kotasyonsuz" sayılır ve adil fiyatı
  Likit olmayan sayfasında verilir. Gösterge de olsa eğriden 300 bp'den fazla sapan fiyat atılır.
- **Uyum kalitesi kapısı:** eğrisi makul aralık dışına çıkan ya da fiyatlama RMSE'si 100 bp'yi aşan gün
  "kötü" sayılır; spread istatistiğine, z-skora, backtest'e ve Kalman'a girmez. Raporun `Geçmiş_Kalite`
  sayfası (panelde **Veri kalitesi**) kötü günleri ve o gün eğriden en çok sapan 3 seriyi gösterir.
- **TLREF yumuşak çıpa:** Eğrinin bugünden ilk PPK'ya kadarki segmenti TLREF'e sabit değil, yumuşak
  bağlıdır. Kısa bonolar TLREF'in kalıcı olarak altında/üstünde işlem görüyorsa (ör. TLREF %39, bonolar
  ≈%31 gecelik eşdeğeri) eğri bonolara oturur ve fark **kısa uç bazı** olarak raporlanır. PPK basamaklarına
  zikzak engelleyen düzgünlük önseli uygulanır (Kalman'da da).
- **Uzun uç:** en uzun serinin vadesinden sonra forward düz tutulur; grafikler ve geçmiş tablosu orada kesilir.
- **Göstergeler:** `settings.py > benchmark_isins` (varsayılan 2 yıl TRT130928T38, 5 yıl TRT160431T35,
  10 yıl TRT050935T13; panelden değiştirilebilir). Boş bırakılırsa 1 yıldan uzun vadelerde hacme göre seçilir.
- **Evren filtresi:** yalnızca TRY cinsinden ve ISIN'i TRT/TRB ile başlayan kâğıtlar eğriye girer.

---

## 5. Kontrol: çalışıyor mu, veri doğru mu? (`5_Kontrol.bat`)

Sonuç ekrana yazılır ve `output/kontrol_<tarih>.xlsx`'e kaydedilir; her satır OK, UYARI ya da HATA.

1. Python, paketler, blpapi; Anaconda paketleri sonradan pip ile değiştirilmiş mi.
2. Bloomberg bağlantısı; kimlik formatı (`sec_template`) çalışıyor mu (çalışmıyorsa diğer
   formatları dener ve çalışanı söyler); BOND.xlsx'teki her kimlik tanınıyor mu, ISIN'i bulundu mu.
3. Bugünün fiyatları: kaç seri ISL1/BGN/BVAL'den geldi, serilerin yarısından fazlası BVAL'e
   düştüyse uyarı. Fiyatı gelmeyen kaynak için **teşhis**: birkaç seride `PX_LAST`, `PX_MID`,
   `PX_BID`, `PX_ASK` alanlarını farklı kimlik formatlarıyla ister ve Bloomberg'in mesajını
   (`Kaynak_Teşhisi` sayfası) yorumlar: yetki/abonelik eksikliği mi, alan mı boş, format mı yanlış.
   `fiyat_kontrol_<tarih>.xlsx` de yazılır.
4. Her seride tür, kupon, vade, fiyat ve fiyat tarihi; bozuk ya da bayat fiyatlar. Modelin hesabı
   Bloomberg'inkiyle (seçilen kaynağın getirisiyle) aynı valörde karşılaştırılır:
   - **İşlemiş faiz** tutmuyorsa kupon takvimi ya da valör yanlıştır.
   - **Getiri** farkı bütün serilerde aynıysa yalnızca bileşik/basit getiri farkıdır; tek seride
     farklıysa o serinin fiyatı ya da kuponu yanlıştır.
   - **Valör** farklıysa doğru `settle_lag_days` değerini söyler.
5. Çıpa (TLREF) tickerı veri döndürüyor mu.
6. Son 30 günde her serinin kaç gün iki yönlü kotasyonu var, hangi kaynaktan.
7. Bugünkü verilerle eğri kurulur; eğriden 50 bp'den fazla sapan seriler listelenir (çoğu zaman
   yanlış kaynak, bayat fiyat ya da yanlış ISIN).

Bloomberg'siz: `python kontrol.py --csv data` daha önce çekilmiş veriyi kontrol eder.

**Elle çapraz kontrol** (ilk kurulumda 2–3 seri): Terminal'de seriyi açın. `ALLQ` ekranındaki
fiyatları fiyat kontrol Excel'iyle, `DES` ekranındaki kupon ve vadeyi kontrol raporuyla, `YAS`
ekranındaki getiriyi raporla karşılaştırın.

---

## 6. Elle tutulan iki dosya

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

---

## 7. Komut satırından (isteğe bağlı)

`.bat` dosyalarının yaptığı her şey komutla da yapılabilir (Anaconda Prompt'ta, kurulum klasöründe):

```bash
python run_bloomberg.py                 # = 3_Bloomberg_Gun_Sonu.bat (geçmiş + bugün)
python run_bloomberg.py --no-backtest   # hızlı: yalnızca bugünkü tablolar
python fiyat_kontrol.py                 # = 4_Fiyat_Kontrol.bat
python fiyat_kontrol.py --sablon        # Bloomberg'siz Fiyat_Kontrol.xlsx şablonu
python kontrol.py                       # = 5_Kontrol.bat
python kontrol.py --csv data            # çekilmiş veriyi Bloomberg'siz kontrol
python run_csv.py --data data           # çekilmiş veriyle modeli yeniden çalıştır
python demo_synthetic.py                # = 2_Deneme_Sentetik.bat
pip install -r requirements.txt         # = 1_Paketleri_Kur.bat
```

`demo_synthetic.py` **sentetik** (gerçek olmayan) bir piyasa üretir, modeli uçtan uca çalıştırır
ve bilinen doğru değerleri ne kadar geri bulduğunu `output_synthetic/dogrulama_SENTETIK.txt`'e yazar.

Geliştirme: Kodda değişiklik yaptıktan sonra kurulum dosyalarını `python tools/build_installer.py`
ile yeniden üretin (`kurulum/dibs_kurulum.py`, `kurulum/Kurulumu_Baslat.bat`).

---

## 8. Ana rapor sayfaları (`output/dibs_egri_<tarih>.xlsx`)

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

- **Kotasyonu yokmuş gibi fiyatlama (MAE):** Kalman 5,5 bp, statik model 10,6 bp, bayat fiyat
  14,0 bp. Son kotasyonu 10 günden eski serilerde: Kalman 10,0 bp, bayat fiyat 43,6 bp.
- **Likit olmayan seri fiyatı:** tahmini spread ile gerçek spread arasında korelasyon 0,82, ortalama
  mutlak fark 7,0 bp.
- **Bulut kalibrasyonu:** Gerçek getiri, %90 bandın içinde zamanın %93'ünde kaldı. Bugün
  kotasyonu olmayan serilerde de oran aynı. Bantlar hafif temkinli.
- **Sinyaller:** Maliyet sonrasında yalnızca gösterge-spread kaynağı pozitif (+2,7 bp/işlem).
  Svensson tabanlı sinyaller, PPK basamaklarını göremediği için zarar ediyor.
- **Bozuk veri testi** (gerçekte görülen iki sorun sentetik veriye eklendi: vadesine 80 gün kala
  fiyatı donmuş, hacmi en yüksek bir bono ve TLREF'in bonoların ima ettiğinden 800 bp yüksek olması):
  önceki sürümde 0,25 yıl sıfır faiz %85'e çıkıyor, kısa bonolar eğriden 600 bp sapıyor, Kalman
  basamakları %41→31→35 zikzak yapıyordu. Bu sürümde bozuk fiyat 16 gün ayıklandı, sıfır faiz %52'yi
  geçmedi, kısa bonolarda sapma 6 bp ve 1 bp, Kalman basamakları %33,8→33,3→32,9 (baz yakalandı).
- **Olay filtresi:** Sentetik piyasada TCMB alımının etkisi birkaç günde söndüğü için SAT
  engelinin katkısı sınırlı çıktı. Gerçek veride Merkez aynı seriyi tekrar tekrar alıyorsa
  sonuç farklı olabilir; `BT_Sinyal_Kaynaklar` sayfasında `pc` ile `pc+olay` satırlarını kıyaslayın.

## Bilinen sınırlamalar ve sıradaki adımlar

- Türkiye resmi tatilleri valör hesabına dahil değil. Hesap yalnızca hafta sonunu atlıyor.
- Geçmiş günlerde kaynak seçimi (ISL1 → BGN → BVAL) yaklaşıktır: BDH'de `LAST_UPDATE_DT` olmadığı için
  "bugün güncellenmiş" yerine "önceki günden taşınmamış" ölçütü kullanılır. Bugünkü seçim kesindir.
- TCMB alım duyuruları `events.csv`'ye elle girilir; haber akışından otomatik çekme henüz yok.
- Kalman ayarları sentetik veride kalibre edildi. Gerçek veride `BT_Kalibrasyon` sayfasındaki
  kapsama oranları nominalden belirgin saparsa `kf_q_bp_day` ve `kf_dev_sd_bp` ayarlanmalı.
- TÜFE'ye ve TLREF'e endeksli kâğıtlar için ayrı eğri henüz yok. Şu an sadece eğriden ayrılıyorlar.
- İhale takvimi etkisi (yeniden ihraç öncesi ucuzlama) henüz bir değişken olarak eklenmedi.
- 2027'nin ikinci yarısının PPK tarihleri açıklandığında `dibs_curve/config.py` içindeki
  `PPK_DATES_DEFAULT` listesine eklenmeli.
- Duyarlılık tablosundaki en iyi hücreyi seçmek geçmişe aşırı uyum riski taşır. Parametreleri
  ileriye dönük (out-of-sample) olarak test edin.
