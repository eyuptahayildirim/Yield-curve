# DİBS getiri eğrisi — trading odaklı, iki katmanlı model

Bloomberg verisiyle nominal DİBS eğrisini kurar ve desk için şu çıktıları üretir:

1. **Fiyatlama/hedge eğrisi:** Gösterge tahvillere oturur; kısa ucu PPK tarihlerinde basamak yapar.
2. **Eğri bulutu (Kalman filtresi):** Her vade ve seri için belirsizlik bandı: göstergede dar,
   veri boşluğunda ve bayat seride geniş; PPK günlerinde genişler, karardan sonra daralır.
3. **Rich/cheap tablosu:** Spread, z-skor, yarı ömür, makas, belirsizlik, carry ve roll-down; sinyaller.
3b. **Fonlama analizi:** TLREF ± bp fonlamayla her serinin taşıması, kayması ve başabaş getiri
   değişimi; fonlamaya göre ucuz/pahalı (panelde anında, raporda `Fonlama_Taşıma`).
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
| `4_Fiyat_Kontrol.bat` | Yalnızca fiyat gününün (hafta sonu: son iş günü) fiyatlarını çeker, fiyat kontrol Excel'ini yazar (hızlı) | Fiyatlardan şüphelendiğinizde |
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
   - `settle_lag_days` — valör gecikmesi (T+0 = 0). Valör Türkiye takvimiyle hesaplanır (bölüm 4c);
     `5_Kontrol.bat` Bloomberg'in valörüyle aynı değilse söyler.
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
   - **Genel bakış:** fiyat günü ve valör, RMSE, TLREF, kısa uç bazı (TLREF'e ve politika faizine göre),
     sinyal sayısı, bugünkü uyum; **tarih süreci şeridi** (çalıştırma → fiyat günü → valör → sonraki PPK);
     eğri grafiği (piyasa noktaları, model getirileri, sıfır ve par getiri, Kalman %90 bandı), fiyat
     kaynakları, sinyaller, gecelik faiz yolu (TLREF, politika faizi ve fonlama çizgileriyle).
   - **Fonlama / taşıma:** fonlama tabanı (TLREF / politika faizi / sabit), ± bp (ör. +100, −100) ve ufuk
     (1 gün, 1 hafta, 1 ay, 3 ay, ilk PPK'ya kadar) girin; her seri için taşıma, kayma, başabaş ve
     fonlamaya göre ucuz/pahalı anında hesaplanır (bölüm 4d).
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
| Takvim ve valör | `tatiller.csv` | Resmi tatiller (tam/yarım gün); şimdi çalıştırınca fiyat günü ve valör ne olur |
| Ayarlar | `ayarlar.json` | Göstergeler, geçmiş gün sayısı, valör gecikmesi, politika faizi, fonlama spread'i ve taşıma ufku, kaynak sırası, kimlik kalıbı, TLREF tickerı, veri temizliği eşikleri, sinyal eşikleri |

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

1. **ISL1**'in `LAST_UPDATE_DT`'si **fiyat günü** ve `PX_LAST`'ı doluysa → ISL1 fiyatı.
2. ISL1'in tarihi eskiyse: **BGN**'in `LAST_UPDATE_DT`'si fiyat günü ve `PX_LAST`'ı doluysa → BGN fiyatı.
3. BGN'in tarihi de eskiyse → **BVAL** fiyatı (tarihine bakılmaz).

**Fiyat günü** = bugün iş günüyse bugün; cumartesi, pazar ya da tatilde son iş günü. Hafta sonu
çalışırken fiyatlar cumadan kalır ve cuma güncellenen kaynak "güncel" sayılır (bölüm 4c).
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
| Excel'in seçimi: kaynak, fiyat, fiyat tarihi | Yukarıdaki kural, Excel formülüyle; fiyat günü B1 = `İŞGÜNÜ(BUGÜN()+1;-1;Tatiller)`, valör D1 |
| Python'un seçimi: kaynak, fiyat, fiyat tarihi | Programın çektiği ve modelde kullandığı değerler |
| fark, durum | `AYNI` (yeşil) / `BAYAT`, `YOK` (sarı) / `KAYNAK FARKLI`, `FİYAT FARKLI` (kırmızı) |
| not (Python) | Kaynak bonoda fiyat yerine basit faiz verdiyse: ham değer ve modelin kullandığı fiyat |

**Bonolarda faiz kotasyonu:** Bazı kaynaklar (ör. ISL1) kuponsuz senetlerde `PX_LAST`'ı fiyat yerine
piyasa usulü **basit faiz** olarak verir (34,00 = %34). Model bunu tanır (fiyat olarak okununca getiri
anlamsız, basit faiz olarak okununca makul) ve fiyata çevirir: `fiyat = 100 / (1 + faiz × gün / 365)`.
Alış/satış faizleri de çevrilir (faizde alış > satış, fiyatta tersi). 1 yıldan uzun kuponsuzlarda
yıllık bileşik faiz yorumu da denenir; komşu serilere en yakını seçilir. Çevrilenler `Geçmiş_Kalite`
sayfasında ve panelde **Veri kalitesi**'nde listelenir.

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
- **TLREF çıpası çok zayıf:** Eğrinin bugünden ilk PPK'ya kadarki segmenti TLREF'e çok zayıf bağlıdır
  (`lam_anchor` = 0,0001). TLREF haftalık repo kapalıyken politika faizini değil koridorun üstünü
  (gecelik borç verme) izler; kısa bonolar da TLREF'ten kalıcı farklı işlem görebilir. İlk segmentte
  vadesi dolan bono yokken güçlü bir çıpa bu farkı bir sonraki PPK'ya sahte indirim olarak yığardı
  (sentetik testte gerçek −600 bp baz −130 bp, ilk PPK adımı −170 yerine −765 bp çıkıyordu). Şimdi segment
  bono varsa veriden, yoksa "sonraki PPK'da değişim yok" önselinden belirlenir; fark **kısa uç bazı**
  olarak TLREF'e ve politika faizine göre raporlanır. PPK basamaklarına zikzak engelleyen düzgünlük
  önseli uygulanır (Kalman'da da).
- **Kupon takvimi:** Hazine kuponları 6 ayda bir = **182 günde** bir öder (364 günlük kupon yılı); vadeler
  ve kupon günleri bu yüzden hep çarşambaya denk gelir. Kupon tarihleri vadeden geriye 182'şer gün
  sayılır, işlemiş faiz = dönem kuponu × gün / 182. `5_Kontrol.bat` sonraki kupon tarihini ve işlemiş
  faizi Bloomberg'le (`NXT_CPN_DT`, `INT_ACC`) karşılaştırır.
- **Par getiri:** Grafikteki noktalar kuponlu seri getirisidir; sıfır faiz eğrisiyle değil par getiri
  eğrisiyle (yeşil-mavi noktalı) kıyaslanır. Yüksek faizde kupon etkisi uzun uçta 2–3 puana çıkar.
- **Uzun uç:** en uzun serinin vadesinden sonra forward düz tutulur; grafikler ve geçmiş tablosu orada kesilir.
- **Göstergeler:** `settings.py > benchmark_isins` (varsayılan 2 yıl TRT130928T38, 5 yıl TRT160431T35,
  10 yıl TRT050935T13; panelden değiştirilebilir). Boş bırakılırsa 1 yıldan uzun vadelerde hacme göre seçilir.
- **Evren filtresi:** yalnızca TRY cinsinden ve ISIN'i TRT/TRB ile başlayan kâğıtlar eğriye girer.

---

## 4c. Tarih süreci: fiyat günü ve valör (Türkiye takvimi)

| Çalıştırma | Fiyat günü | Valör |
|---|---|---|
| İş günü (ör. cuma akşamı) | o gün | o gün (T+0) |
| Cumartesi / pazar | cuma (son iş günü) | pazartesi |
| Pazartesi tatilse, hafta sonu | cuma | salı |
| Bayram tatilinde | tatilden önceki son iş günü | tatilden sonraki ilk iş günü |

- Kaynak şelalesi `LAST_UPDATE_DT`'yi fiyat gününe göre değerlendirir; hafta sonu ISL1 cuma güncellendiyse
  ISL1 seçilir (önceden hafta sonu her şey BVAL'a düşüyordu).
- Model bugünkü fotoğrafı fiyat gününün fiyatları ve valörle kurar. Kısa vadeli bonoların getirisi
  valöre çok duyarlıdır (60 günlük bonoda 1 günlük valör farkı ≈ 70 bp).
- Geçmişte her fiyat günü için valör o gündür (+ valör gecikmesi); tatil günlerine düşen Bloomberg
  satırları geçmişten çıkarılır.
- Tatiller kurulum klasöründeki `tatiller.csv`'den okunur (panel → **Takvim ve valör**). Dosya yoksa
  yerleşik liste kullanılır: 2024–2027 resmi tatilleri, dini bayramlar Diyanet takvimine göre.
  2028 bayramlarını Diyanet takvimi yayımlanınca ekleyin; panel listenin bittiğini uyarır. Arife ve
  28 Ekim yarım gündür, iş günü sayılır (piyasa kapalıysa türünü "tam" yapın).
- Program her çalıştırmada Bloomberg'in valörünü (`SETTLE_DT`) de alır; takvimle farklıysa uyarır.
- Fiyat kontrol Excel'inde fiyat günü B1, valör D1 hücresinde; tatiller `Tatiller` sayfasında.

## 4d. Fonlama maliyetine göre ucuz / pahalı

Pozisyon gecelik repo ile fonlanır: fonlama = taban (TLREF, politika faizi ya da sabit oran) ± spread,
basit faiz, her gün yenilenir. Ufuk içindeki kupon/itfa borcu azaltır. Panelde **Fonlama / taşıma**
sayfasında spread'e +100 ya da −100 yazınca bütün seriler anında yeniden hesaplanır.

| Sütun | Anlamı |
|---|---|
| getiri − fonlama (bp) | serinin bileşik getirisi − fonlamanın bileşik eşdeğeri (kaba gösterge) |
| taşıma (TL / 1 mn) | getiri değişmezse ufuk sonundaki kâr/zarar |
| kayma (TL / 1 mn) | eğri bugünkü şekliyle kalırsa vade kısalmasından gelen kâr/zarar |
| başabaş (bp) | ufuk sonunda getiri bu kadar yükselirse K/Z sıfır; + = fonlamaya göre ucuz, − = pahalı |
| toplam avantaj (bp) | kayma dahil başabaş + modelin rich/cheap avantajı |
| fonlamaya göre | UCUZ / PAHALI / NÖTR (başabaş makasın yarısından küçükse) |

"Rapor varsayılanı yap" düğmesi spread ve ufku Ayarlar'a yazar; Excel raporunun `Fonlama_Taşıma`
sayfası ve RichCheap'teki carry sütunları bir sonraki çalıştırmada bu değerlerle hesaplanır.
Politika faizi Ayarlar'dan girilir (PPK kararından sonra güncelleyin).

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
| Özet | Fiyat günü, valör, çalıştırma zamanı, uyum hatası (RMSE), göstergeler, çıpa faizi, kısa uç bazı (TLREF ve politika faizine göre), faizden çevrilen bonolar, fonlama, sinyal sayısı, notlar |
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
| Geçmiş_Kalite | Kötü uyumlu günler, ayıklanan veri hataları, faizden fiyata çevrilen bonolar, en çok sapan seriler |
| Fonlama_Taşıma | Ayarlardaki fonlama (TLREF + bp) ve ufukla: taşıma, kayma, başabaş, fonlamaya göre ucuz/pahalı |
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

- **Kotasyonu yokmuş gibi fiyatlama (MAE):** Kalman 6,7 bp, statik model 13,8 bp, bayat fiyat
  16,8 bp. Son kotasyonu 10 günden eski serilerde: Kalman 9,0 bp, bayat fiyat 41,2 bp. (0.6.0'da
  sentetik piyasa Türkiye tatillerini ve 182 günlük kuponu kullanıyor; sayılar önceki sürümle doğrudan
  kıyaslanamaz. Aynı veride 0.5.0 kodu 6,7 / 12,8 bp veriyor: fark yalnızca zayıflatılan TLREF çıpasından.
  Bu sentetik piyasada TLREF bonolarla tutarlı olduğu için güçlü çıpa avantajlı; gerçekte TLREF ile
  bonolar arasında yüzlerce bp baz olduğundan zayıf çıpa seçildi.)
- **Likit olmayan seri fiyatı:** tahmini spread ile gerçek spread arasında korelasyon 0,84, ortalama
  mutlak fark 5,8 bp.
- **Bulut kalibrasyonu:** Gerçek getiri, %90 bandın içinde zamanın %95'inde kaldı. Bugün
  kotasyonu olmayan serilerde de oran aynı. Bantlar biraz temkinli.
- **Sinyaller:** Maliyet sonrasında yalnızca gösterge-spread kaynağı pozitif (+3,5 bp/işlem).
  Svensson tabanlı sinyaller, PPK basamaklarını göremediği için zarar ediyor.
- **Bozuk veri testi** (gerçekte görülen iki sorun sentetik veriye eklendi: vadesine 80 gün kala
  fiyatı donmuş, hacmi en yüksek bir bono ve TLREF'in bonoların ima ettiğinden 800 bp yüksek olması):
  0.4'te 0,25 yıl sıfır faiz %85'e çıkıyor, kısa bonolar eğriden 600 bp sapıyor, Kalman
  basamakları %41→31→35 zikzak yapıyordu. Bu sürümde bozuk fiyat 20 gün ayıklandı, sıfır faiz %45'i
  geçmedi, kısa bonoda sapma 2 bp, Kalman basamakları %31,8→31,1→30,7 (baz yakalandı).
- **Baz testi** (TLREF bonolardan 600 bp yüksek, Kalman kapalı): ilk segmentte bono yokken kısa uç bazı
  ve ilk PPK adımı — çıpa 0,01 ile −131 / −765 bp, çıpa 0,0001 ile −612 / −160 bp (doğrusu ≈ −600 / −170).
- **Olay filtresi:** Sentetik piyasada TCMB alımının etkisi birkaç günde söndüğü için SAT
  engelinin katkısı sınırlı çıktı. Gerçek veride Merkez aynı seriyi tekrar tekrar alıyorsa
  sonuç farklı olabilir; `BT_Sinyal_Kaynaklar` sayfasında `pc` ile `pc+olay` satırlarını kıyaslayın.

## Bilinen sınırlamalar ve sıradaki adımlar

- Tatil listesi 2027 sonuna kadar dolu; 2028 dini bayramları Diyanet takvimi yayımlanınca panelden
  eklenmeli. Hükümetin ilan ettiği ek idari izin günleri piyasa tatili değilse eklenmemeli.
- Fonlama analizi seriyi tek başına (outright) değerlendirir; fonlama oranı ufuk boyunca sabit kabul
  edilir (PPK'da fonlamanın değişmesi henüz hesaba girmiyor).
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
