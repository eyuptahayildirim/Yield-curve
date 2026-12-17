"""Depodaki proje dosyalarından tek dosyalık kurulum betiği üretir.

    python tools/build_installer.py            ->  kurulum/dibs_kurulum.py

Üretilen dosya düz metindir: her proje dosyası satır satır, okunabilir Python
string'leri olarak içine gömülür (sıkıştırma ya da base64 yok).
"""
from __future__ import annotations

import datetime as dt
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "kurulum" / "dibs_kurulum.py"
OUT_BAT = ROOT / "kurulum" / "Kurulumu_Baslat.bat"

# Kurulumu_Baslat.bat: _ortam.bat'taki Anaconda bulma/aktif etme kodunu alt program olarak içerir
BAT_HEAD = """@echo off
rem ======================================================================
rem  DIBS egri - KURULUMU BASLATIR. dibs_kurulum.py ile ayni klasorde durmali.
rem  Anaconda'yi bulur, conda activate yapar ve dibs_kurulum.py'yi
rem  Anaconda'nin python.exe'siyle calistirir (app_eyup.bat'taki gibi).
rem ======================================================================
cd /d "%~dp0"
call :ortam
if errorlevel 1 goto :hata
cd /d "%~dp0"
"%PY%" "%~dp0dibs_kurulum.py" %*
if errorlevel 1 goto :hata
exit /b 0
:hata
echo.
echo Kurulum tamamlanamadi. Yukaridaki mesajlara bakin.
pause
exit /b 1

rem ======================================================================
rem  Asagisi proje klasorundeki _ortam.bat ile aynidir.
rem ======================================================================
:ortam
"""


def build_bat() -> None:
    src = (ROOT / "_ortam.bat").read_bytes().decode("ascii").replace("\r\n", "\n")
    body = src.split("\n", 1)[1] if src.startswith("@echo off") else src
    text = (BAT_HEAD + body).replace("\r\n", "\n").replace("\n", "\r\n")
    OUT_BAT.write_bytes(text.encode("ascii"))

# kurulum/ dışarıda: kurulum dosyası kendi içine gömülmesin
EXCLUDE_DIRS = {".git", "data", "output", "data_synthetic", "output_synthetic", "dist", "kurulum", "__pycache__",
                ".venv", "venv"}
EXCLUDE_ANYWHERE = {".git", "__pycache__", ".venv", "venv"}
EURUSD_EXCLUDE = {"outputs", "store"}
EXCLUDE_SUFFIX = {".pyc", ".xlsx", ".png", ".jpg"}  # ikili dosyalar gömülmez (Fiyat_Kontrol.xlsx kurulumda üretilir)
PRESERVE_FILES = ["settings.py", "universe.csv", "events.csv", "ppk_scenarios.csv"]


def project_files() -> list[Path]:
    """git'in takip ettiği + henüz eklenmemiş (ama yok sayılmayan) dosyalar."""
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.split("\n")
        files = [ROOT / p for p in out if p]
    except Exception:
        files = [p for p in ROOT.rglob("*") if p.is_file()]
    keep = []
    for p in files:
        rel = p.relative_to(ROOT)
        # veri/çıktı klasörleri yalnızca en üstte (ve eurusd_algo/ altında) dışarıda; eurusd_algo/algo/data/ koddur
        top = rel.parts[1] if rel.parts[0] == "eurusd_algo" and len(rel.parts) > 1 else rel.parts[0]
        if (top in EXCLUDE_DIRS or top in EURUSD_EXCLUDE and rel.parts[0] == "eurusd_algo"
                or any(part in EXCLUDE_ANYWHERE for part in rel.parts)
                or p.suffix in EXCLUDE_SUFFIX or not p.is_file()):
            continue
        keep.append(p)
    return sorted(keep, key=lambda p: str(p.relative_to(ROOT)))


def shipped_hashes() -> dict:
    """Korunan dosyaların depoda daha önce yayımlanmış bütün sürümlerinin sha256 özetleri.
    Kullanıcının dosyası bunlardan biriyle birebir aynıysa elle değiştirilmemiştir: güncellenebilir."""
    import hashlib

    out = {}
    for rel in PRESERVE_FILES:
        try:
            revs = subprocess.run(["git", "log", "--format=%H", "--", rel], cwd=ROOT, capture_output=True,
                                  text=True, check=True).stdout.split()
        except Exception:
            revs = []
        hs = set()
        for h in revs:
            try:
                data = subprocess.run(["git", "show", f"{h}:{rel}"], cwd=ROOT, capture_output=True,
                                      check=True).stdout
                hs.add(hashlib.sha256(data).hexdigest())
            except Exception:
                pass
        out[rel] = sorted(hs)
    return out


def embed(path: Path) -> str:
    data = path.read_bytes().decode("utf-8")
    lines = data.splitlines(keepends=True)
    rel = path.relative_to(ROOT).as_posix()
    body = "\n".join(f"    {line!r}" for line in lines) if lines else "    ''"
    return f"FILES[{rel!r}] = (\n{body}\n)\n"


TEMPLATE = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DİBS getiri eğrisi + EURUSD algo — TEK DOSYALIK KURULUM  (sürüm __VERSION__, üretim __BUILT__)

Çalıştırma
    Windows + Anaconda: yanındaki Kurulumu_Baslat.bat dosyasına çift tıklayın (Anaconda'yı
    kendisi bulur, "conda activate" yapar ve bu dosyayı Anaconda'nın python.exe'siyle çalıştırır).
    Elle:  "C:\\Users\\...\\Anaconda3\\python.exe" dibs_kurulum.py
    python dibs_kurulum.py              sorular sorarak kurar
    python dibs_kurulum.py --evet       soru sormadan, varsayılanlarla kurar
Seçenekler
    --hedef KLASÖR    kurulum klasörü (varsayılan: bu dosyanın yanında "Yield-curve")
    --paket-yok       Python paketlerini kurma
    --blpapi-yok      Bloomberg API'yi (blpapi) kurma
    --demo            kurulumdan sonra sentetik denemeyi çalıştır
    --acma            bitince klasörü dosya gezgininde açma

Ne yapar
    1) Hedef klasörü ve içindeki dibs_curve/, data/, output/, tools/ klasörlerini oluşturur.
    2) Proje dosyalarını yazar. Sizin düzenlediğiniz settings.py, universe.csv, events.csv ve
       ppk_scenarios.csv zaten varsa ÜZERİNE YAZMAZ; yeni sürümü yanına *.yeni olarak koyar
       (hiç değiştirmediyseniz yeni sürümle günceller). Fiyat_Kontrol.xlsx şablonunu üretir.
    3) Python paketlerinden yalnızca EKSİK ya da ÇOK ESKİ olanları pip ile kurar; Anaconda'da
       zaten kurulu olan paketlere dokunmaz. Bloomberg API'yi (blpapi) kurulu değilse kurar.
    4) .bat dosyalarının kullanacağı python.exe yolunu _ortam.bat dosyasına yazar.
    5) İsterseniz sentetik (gerçek olmayan) veriyle denemeyi çalıştırır.
    6) Klasörü dosya gezgininde açar ve isterseniz paneli (0_Panel.bat) başlatır.
    Ayrıca EURUSD algo projesini (eurusd_algo/, sanal trade) aynı klasöre kurar; 7_, 8_ ve 9_
    ile başlayan .bat dosyaları ve paneldeki EURUSD işleri onu çalıştırır.

Gereksinim: Python 3.9 veya üstü (Python 3.9.12 / Anaconda 2022.05 paket sürümleriyle test edildi).

Bu dosya düz metindir. İçindeki bütün proje dosyaları aşağıda satır satır okunabilir.
İnternete yalnızca pip ile paket kurarken çıkar.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

VERSION = "__VERSION__"
BUILT = "__BUILT__"
PRESERVE = {"settings.py", "universe.csv", "events.csv", "ppk_scenarios.csv"}
# Önceki sürümlerin bu dosyalarının özetleri: sizinki bunlardan biriyle aynıysa (hiç
# değiştirmediyseniz) yeni sürümle güncellenir; değiştirdiyseniz korunur.
SHIPPED_HASHES: dict = __HASHES__
OBSOLETE = ["4_Bloomberg_Canli.bat", "9_EURUSD_Canli.bat"]  # eski sürümlerden kalan, artık kullanılmayan dosyalar
# Korunan (sizin değiştirdiğiniz) dosyalarda yapılan dar güncellemeler: (aranan satır, yerine)
MIGRATIONS = {
    "settings.py": [
        ("    anchor_ticker=None,", '    anchor_ticker="BISTTREF Index",  # TLREF (kurulum güncellemesiyle yazıldı)'),
        # BOND.xlsx kimlikleriyle çekim (YN434207@BVAL Corp): eski varsayılan kalıplar güncellenir
        ('    sec_template="/isin/{isin}@{pcs}",', '    sec_template="{id}@{pcs} Corp",  # BOND.xlsx kimlikleri'),
        ('    sec_template="{isin} {pcs} ISIN",', '    sec_template="{id}@{pcs} Corp",  # BOND.xlsx kimlikleri'),
        ('    excel_sec_template="{isin} {pcs} ISIN",', '    excel_sec_template="{id}@{pcs} Corp",'),
        # göstergeler: 2 yıl TRT130928T38, 5 yıl TRT160431T35, 10 yıl TRT050935T13
        ('    benchmark_isins=[],', '    benchmark_isins=["TRT130928T38", "TRT160431T35", "TRT050935T13"],'),
    ],
}
EMPTY_DIRS = ["data", "output", "eurusd_algo/data/raw", "eurusd_algo/outputs"]
BLPAPI_INDEX = "https://blpapi.bloomberg.com/repository/releases/python/simple/"

FILES: dict[str, str] = {}

# ============================================================================ proje dosyaları
__FILES__
# ============================================================================ kurulum


def say(msg: str = "") -> None:
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"), flush=True)


def ask(question: str, default: bool, auto: bool) -> bool:
    if auto or not sys.stdin or not sys.stdin.isatty():
        return default
    hint = "[E/h]" if default else "[e/H]"
    try:
        ans = input(f"{question} {hint} ").strip().lower()
    except EOFError:
        return default
    if not ans:
        return default
    return ans[0] in ("e", "y")


def write_files(target: Path) -> tuple:
    written, kept, updated, migrated = 0, [], [], []
    for rel, content in FILES.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if rel in PRESERVE and path.exists():
            old = path.read_text(encoding="utf-8", errors="replace")
            if old == content:
                continue
            unchanged = hashlib.sha256(path.read_bytes()).hexdigest() in SHIPPED_HASHES.get(rel, [])
            if not unchanged:  # sizin değiştirdiğiniz dosya: korunur, yenisi yanına
                with open(path.with_name(path.name + ".yeni"), "w", encoding="utf-8", newline="") as f:
                    f.write(content)
                kept.append(rel)
                new_old = old
                for a, b in MIGRATIONS.get(rel, []):
                    if a + "\n" in new_old or a + "\r\n" in new_old:
                        new_old = new_old.replace(a, b, 1)
                        migrated.append(f"{rel}: {b.strip().split('  #')[0]}")
                if new_old != old:
                    with open(path, "w", encoding="utf-8", newline="") as f:
                        f.write(new_old)
                continue
            updated.append(rel)  # hiç değiştirilmemiş eski sürüm: güncellenir
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        written += 1
    for d in EMPTY_DIRS:
        (target / d).mkdir(parents=True, exist_ok=True)
    for rel in OBSOLETE:
        try:
            (target / rel).unlink()
        except OSError:
            pass
    return written, kept, updated, migrated


def pip_install(args: list[str], cwd: Path) -> bool:
    cmd = [sys.executable, "-m", "pip", "install", *args]
    say("  > " + " ".join(cmd))
    try:
        return subprocess.call(cmd, cwd=str(cwd)) == 0
    except Exception as e:  # pip yoksa vb.
        say(f"  pip çalıştırılamadı: {e}")
        return False


def load_ortam(target: Path):
    """Kurulan dibs_curve/ortam.py'yi (yalnızca standart kütüphane) yükler."""
    spec = importlib.util.spec_from_file_location("dibs_kurulum_ortam", str(target / "dibs_curve" / "ortam.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def fill_python_path(target: Path, exe: str) -> str | None:
    """_ortam.bat içindeki PY_FIXED satırına python.exe yolunu yazar (.bat'lar bu Python'u kullanır)."""
    bat = target / "_ortam.bat"
    if not bat.exists() or not exe:
        return None
    p = Path(exe)
    if p.name.lower() == "pythonw.exe" and (p.parent / "python.exe").exists():
        p = p.parent / "python.exe"
    s = str(p)
    # .bat dosyası ASCII; Türkçe karakterli ya da özel işaretli yolda .bat Anaconda'yı kendisi arar
    if not s.isascii() or any(c in s for c in '%!^&"<>|'):
        return None
    with open(bat, encoding="ascii", newline="") as f:
        text = f.read()
    marker = 'set "PY_FIXED="'
    if marker not in text:
        return None
    with open(bat, "w", encoding="ascii", newline="") as f:
        f.write(text.replace(marker, f'set "PY_FIXED={s}"', 1))
    return s


def open_folder(path: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def main() -> int:
    if sys.version_info < (3, 9):
        say(f"Python 3.9 veya üstü gerekiyor; bu Python {sys.version.split()[0]}.")
        return 1
    ap = argparse.ArgumentParser(description="DİBS getiri eğrisi — tek dosyalık kurulum")
    ap.add_argument("--hedef", default=None, help="kurulum klasörü")
    ap.add_argument("--evet", action="store_true", help="soru sormadan varsayılanlarla kur")
    ap.add_argument("--paket-yok", action="store_true", help="Python paketlerini kurma")
    ap.add_argument("--blpapi-yok", action="store_true", help="Bloomberg API'yi kurma")
    ap.add_argument("--demo", action="store_true", help="sentetik denemeyi çalıştır")
    ap.add_argument("--acma", action="store_true", help="bitince klasörü açma")
    a = ap.parse_args()

    say("=" * 64)
    say(f" DİBS getiri eğrisi — kurulum (sürüm {VERSION}, {BUILT})")
    say(f" Python {sys.version.split()[0]}  ({sys.executable})")
    say("=" * 64)
    default_target = Path(__file__).resolve().parent / "Yield-curve"
    target = Path(a.hedef).expanduser() if a.hedef else default_target
    if not a.hedef and not a.evet and sys.stdin and sys.stdin.isatty():
        try:
            ans = input(f"Kurulum klasörü [{default_target}]: ").strip().strip('"')
        except EOFError:
            ans = ""
        if ans:
            target = Path(ans).expanduser()
    target = target.resolve()
    update = target.exists() and any(target.iterdir())
    say(f"\nKlasör: {target}" + ("  (var olan kurulum güncellenecek)" if update else ""))

    written, kept, updated, migrated = write_files(target)
    say(f"  {written} dosya yazıldı; data/ ve output/ klasörleri hazır.")
    for rel in kept:
        say(f"  {rel} sizin sürümünüz korundu; yeni şablon {rel}.yeni olarak kondu.")
    for rel in updated:
        say(f"  {rel} değiştirilmemişti; yeni sürümle güncellendi.")
    for m in migrated:
        say(f"  {m} olarak güncellendi (dosyanızın geri kalanına dokunulmadı).")

    if os.name == "nt":
        py = fill_python_path(target, sys.executable)
        say(f"  .bat dosyaları bu Python'u kullanacak: {py}" if py else
            "  .bat dosyaları Anaconda'yı kendisi arayacak (_ortam.bat).")

    ortam = load_ortam(target)
    # 1) eski bir kurulum Anaconda paketlerini pip ile yükseltmiş mi?
    changed = ortam.pip_ile_degisenler()
    if changed:
        say("\nDİKKAT: Anaconda'nın kendi kurduğu şu paketlerin sürümü sonradan pip ile değiştirilmiş:")
        for d, c, h in changed:
            say(f"    {d}: Anaconda {c}  ->  şu an {h}")
        say("  Bu model iki durumda da çalışır. Aynı Anaconda'yı kullanan başka programlarınız bozulduysa")
        say("  Anaconda'nın sürümlerine geri dönebilirsiniz:")
        say("    " + ortam.geri_alma_komutu(changed))
        if ask("  Şimdi geri dönülsün mü?", False, a.evet):
            ok = pip_install([f"{d}=={c}" for d, c, _ in changed], target)
            say("  Geri dönüldü." if ok else "  Geri dönülemedi — yukarıdaki komutu daha sonra elle çalıştırın.")
    # 2) yalnızca eksik ya da çok eski paketler
    if not a.paket_yok:
        missing = ortam.eksik_paketler(target / "requirements.txt")
        if not missing:
            vers = ", ".join(f"{n} {ortam.installed_version(n)}" for n, _ in
                             ortam.read_requirements(target / "requirements.txt"))
            say(f"\nPython paketleri zaten kurulu ({vers}) — pip çalıştırılmadı.")
        else:
            desc = ", ".join(f"{n} (gereken >={v}, kurulu: {h or 'yok'})" for n, v, h in missing)
            say(f"\nEksik ya da eski paketler: {desc}")
            if ask("Yalnızca bunlar pip ile kurulsun mu? (kurulu diğer paketlere dokunulmaz)", True, a.evet):
                ok = pip_install([f"{n}>={v}" if v else n for n, v, _ in missing], target)
                say("  Paketler kuruldu." if ok else "  Paket kurulumu başarısız — şirket proxy ayarlarını kontrol edin.")
    if not a.blpapi_yok:
        bv = ortam.installed_version("blpapi")
        if bv:
            say(f"Bloomberg API (blpapi) zaten kurulu ({bv}).")
        elif ask("Bloomberg API (blpapi) kurulsun mu? (Terminal'in olduğu bilgisayarda gerekli)", True, a.evet):
            ok = pip_install([f"--index-url={BLPAPI_INDEX}", "blpapi"], target)
            say("  blpapi kuruldu." if ok else "  blpapi kurulamadı — daha sonra 1_Paketleri_Kur.bat ile deneyin.")
    # Fiyat kontrol Excel şablonu (ikili dosya olduğu için bu dosyaya gömülmez; burada üretilir)
    if ortam.installed_version("openpyxl"):  # yoksa üretir; eski kimlik formatıyla yazılmışsa ISIN'leri koruyarak yeniler
        rc = subprocess.call([sys.executable, "fiyat_kontrol.py", "--sablon"], cwd=str(target))
        if rc != 0:
            say("  Fiyat_Kontrol.xlsx üretilemedi; daha sonra: python fiyat_kontrol.py --sablon")
    # EURUSD algo Bloomberg Excel şablonu (ikili dosya, burada üretilir)
    if ortam.installed_version("openpyxl") and (target / "eurusd_algo" / "main.py").exists():
        rc = subprocess.call([sys.executable, "main.py", "excel-template"], cwd=str(target / "eurusd_algo"),
                             stdout=subprocess.DEVNULL)
        if rc != 0:
            say("  EURUSD Excel şablonu üretilemedi; daha sonra: eurusd_algo klasöründe python main.py excel-template")
    if a.demo or ask("Sentetik veriyle deneme çalıştırılsın mı? (yaklaşık 1 dakika)", False, a.evet):
        say("  Deneme çalışıyor ...")
        rc = subprocess.call([sys.executable, "demo_synthetic.py"], cwd=str(target))
        say("  Deneme bitti: output_synthetic/ klasörüne bakın." if rc == 0 else "  Deneme hata verdi (yukarıya bakın).")

    say("\nSıradaki adımlar:")
    say("  0_Panel.bat'a çift tıklayın: tarayıcıda panel açılır. Kâğıt listesi (BOND.xlsx), olaylar, PPK")
    say("  tarihleri/senaryoları ve ayarlar oradan düzenlenir; sağ üstteki Çalıştır düğmesi bütün sistemi")
    say("  çalıştırır, sonuçlar (eğri, bulut, rich/cheap, likit olmayan fiyatlar, PPK) panelde görünür.")
    say("  İlk kez: panelde Çalıştır > 'Kurulum ve veri kontrolü' (= 5_Kontrol.bat).")
    say("  Ayrıntılar README.md dosyasında.")
    say("\nEURUSD algo (eurusd_algo/ klasörü, sanal para):")
    say("  7_EURUSD_Deneme.bat      Bloomberg'siz deneme: sentetik veri, eğitim, sanal trade, P&L sayfası.")
    say("  8_EURUSD_Bloomberg.bat   Bloomberg'den 1 dk bid/ask çeker (sadece eksik kısmı), eğitir, P&L sayfasını açar.")
    say("  Canlı sanal trade: panel > EURUSD > Canlı trade > 'Trade başlat' (grafik, TP/SL, oturum P&L).")
    say("  Ayrıntılar eurusd_algo/README.md dosyasında.")
    if not a.acma:
        open_folder(target)
    if os.name == "nt" and not a.evet and ask("\nPanel şimdi açılsın mı?", True, False):
        try:  # kendi penceresinde; bu pencere kapanınca panel kapanmasın
            subprocess.Popen([sys.executable, "panel.py"], cwd=str(target),
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except OSError as e:
            say(f"  Panel açılamadı ({e}); 0_Panel.bat ile açın.")
    if not a.evet and sys.stdin and sys.stdin.isatty() and sys.platform.startswith("win"):
        try:
            input("\nKapatmak için Enter'a basın...")
        except EOFError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def main():
    sys.path.insert(0, str(ROOT))
    try:
        from dibs_curve import __version__ as version
    except Exception:
        version = "?"
    files = project_files()
    body = "\n".join(embed(p) for p in files)
    built = dt.date.today().isoformat()
    # önce sürüm/tarih, en son dosyalar: gömülen dosyalardaki yer tutucular bozulmasın
    hashes = "{\n" + "".join(f"    {k!r}: {v!r},\n" for k, v in shipped_hashes().items()) + "}"
    text = (TEMPLATE.replace("__VERSION__", version).replace("__BUILT__", built).replace("__HASHES__", hashes, 1)
            .replace("__FILES__", body, 1))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    build_bat()
    print(f"{OUT}  ({len(files)} dosya, {OUT.stat().st_size / 1024:.0f} KB)")
    print(f"{OUT_BAT}")
    for p in files:
        print("  ", p.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    main()
