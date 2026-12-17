# Bloomberg veri formatı

## Kısaca

| Kolon | Zorunlu | Örnek | Not |
|---|---|---|---|
| `timestamp_utc` | evet | `2025-10-15 13:45:07` | UTC, `YYYY-MM-DD HH:MM:SS` (milisaniye varsa `.123` eklenebilir) |
| `bid` | evet | `1.16012` | |
| `ask` | evet | `1.16020` | |
| `bid_size` | hayır | `5000000` | Varsa ekle, model derinlik dengesizliğini kullanır |
| `ask_size` | hayır | `3000000` | |
| `last` | hayır | `1.16015` | son işlem fiyatı (LAST_PRICE) |
| `dxy`, `us2y`, `de2y`, `vol1m` | hayır | `99.12` | ek veriler, bkz. aşağı |

**Excel şablonu kullanırsan** (`python main.py excel-template`) bu tabloya uymana gerek yok: her alan ayrı sayfada
(`Bid_1dk`, `Ask_1dk`, `Last_1dk`, `DXY`, `US2Y`, `DE2Y`, `VOL1M`), A kolonu tarih-saat, B kolonu değer. Okuyucu
sayfa adlarından eşleyip birleştirir.

- **Dosya:** CSV (UTF-8). Excel'de "Farklı Kaydet → CSV UTF-8". Türkçe Excel'in `;` ayırıcı ve `,` ondalıklı CSV'si de okunur.
- **Bölme:** Her hafta ayrı dosya. Excel bir sayfada en fazla ~1 milyon satır tutar; saniyelik veriyle bir hafta yaklaşık 430 bin satır eder, bir ay sığmaz.
- **İsim:** `EURUSD_YYYYMMDD.csv` (haftanın ilk günü), hepsi `data/raw/` klasörüne.
- **Satır sıklığı:** Her saniyenin son kotasyonu ya da her tick, ikisi de olur.
- **Kaynak:** Bir yıl boyunca aynı fiyat kaynağı (ör. `EURUSD Curncy`, hep BGN ya da hep aynı kontribütör). Kaynak değişirse spread aniden değişir ve model bunu sinyal sanar.

## Dikkat

- İlk satır sadece başlıklar olsun. Üstte açıklama satırı, birleştirilmiş hücre ya da boş satır olmasın.
- Formül değil değer olarak yapıştır (Bloomberg formülleri dosya açılınca yeniden çalışmaya kalkmasın).
- Saat UTC değilse (ör. terminal İstanbul saatinde veriyorsa) dönüştürmeden bırakabilirsin; `algo/config.py` içinde `source_timezone = "Europe/Istanbul"` yapman yeterli.
- Tarih ve saat ayrı kolonlardaysa (`Tarih`, `Saat`) o da okunur, ama tek kolon tercihim.
- `.xlsx`, `.xlsm` ve `.parquet` da okunur; CSV en hızlısı.

## Ne kadar veri?

Model 1 dakikalık barlarla çalışır ve 2 saatlik yönü tahmin eder. En az 3 ay, ideali 6 ay **1 dakikalık bid ve ask**.
Saniyelik veri de olur ama şart değil; canlı mod çalıştıkça `data/live/` altında saniyelik veri zaten birikir.

## Ek veri (isteğe bağlı)

| Kolon | Bloomberg | Neden |
|---|---|---|
| `us2y`, `de2y` | `USGG2YR Index`, `GDBR2 Index` | ABD-Almanya 2 yıllık faiz farkı EURUSD'nin ana sürücülerinden |
| `dxy` | `DXY Index` | genel dolar hareketi |
| `vol1m` | `EURUSDV1M Curncy` | opsiyon piyasasının beklediği oynaklık (şimdilik sadece kayıt) |
| `bid_size`, `ask_size` | `BID_SIZE`, `ASK_SIZE` | derinlik; GS ekranı okunuyorsa o tercih edilir |

Dosyaları koyduktan sonra kontrol için: `python main.py check`
