"""TimesFM 2.5 kurulumu (isteğe bağlı) — 6_TimesFM_Kur.bat çağırır.

TimesFM Python 3.10+ ister; Anaconda'nızdaki Python 3.9'a dokunmamak için proje klasöründe ayrı bir
ortam kurulur (timesfm_env). Adımlar:
  1) timesfm_env: conda-forge'dan Python 3.11 (conda yoksa Windows 'py -3.11' ile venv)
  2) pip install "timesfm[torch]==2.0.2"   (PyTorch CPU sürümü gelir)
  3) Model ağırlıkları: google/timesfm-2.5-200m-pytorch -> modeller/timesfm-2.5-200m-pytorch (~1 GB)
  4) Deneme tahmini
Toplam disk ~3 GB. Silmek için timesfm_env ve modeller klasörlerini silmeniz yeterli.
Şirket ağı Hugging Face'i engelliyorsa model dosyalarını (model.safetensors, config.json) başka bir
bilgisayardan https://huggingface.co/google/timesfm-2.5-200m-pytorch adresinden indirip
modeller/timesfm-2.5-200m-pytorch klasörüne koyun ve bu programı yeniden çalıştırın.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / "timesfm_env"
MODEL_DIR = ROOT / "modeller" / "timesfm-2.5-200m-pytorch"
PKG = "timesfm[torch]==2.0.2"


def say(m=""):
    try:
        print(m, flush=True)
    except UnicodeEncodeError:
        print(m.encode("ascii", "replace").decode("ascii"), flush=True)


def env_python() -> Path | None:
    for p in (ENV / "python.exe", ENV / "Scripts" / "python.exe", ENV / "bin" / "python"):
        if p.exists():
            return p
    return None


def run(cmd, **kw) -> int:
    say("  > " + " ".join(str(c) for c in cmd))
    try:
        return subprocess.call([str(c) for c in cmd], **kw)
    except OSError as e:
        say(f"    çalıştırılamadı: {e}")
        return 127


def find_conda() -> str | None:
    cands = [os.environ.get("CONDA_EXE")]
    base = Path(sys.executable).resolve().parent
    for b in (base, base.parent, base.parent.parent):
        cands += [b / "Scripts" / "conda.exe", b / "condabin" / "conda.bat", b / "Library" / "bin" / "conda.bat",
                  b / "bin" / "conda"]
    cands.append(shutil.which("conda"))
    for c in cands:
        if c and Path(c).exists():
            return str(c)
    return None


def make_env() -> Path | None:
    py = env_python()
    if py:
        say(f"Ortam var: {py}")
        return py
    conda = find_conda()
    if conda:
        for chan, args in (("conda-forge", ["-c", "conda-forge", "--override-channels"]), ("varsayılan kanal", [])):
            say(f"1) Ayrı ortam kuruluyor ({chan}, Python 3.11)...")
            rc = run([conda, "create", "-y", "-p", ENV, *args, "python=3.11", "pip"])
            py = env_python()
            if rc == 0 and py:
                return py
            if ENV.exists() and not py:
                shutil.rmtree(ENV, ignore_errors=True)
        say("   conda ile kurulamadı; Python başlatıcısı (py) deneniyor...")
    for launcher in (["py", "-3.12"], ["py", "-3.11"], ["py", "-3.10"], ["python3.11"], ["python3.12"]):
        if shutil.which(launcher[0]) is None:
            continue
        if run(launcher + ["-m", "venv", ENV]) == 0 and env_python():
            return env_python()
    say("HATA: Python 3.10+ ortamı kurulamadı. Seçenekler:")
    say("  - python.org'dan Python 3.11 kurun ve bu programı yeniden çalıştırın, ya da")
    say("  - kendi kurduğunuz bir Python 3.10+ ortamının python.exe yolunu panel > Ayarlar > TimesFM Python'a yazın")
    return None


def main() -> int:
    say(__doc__)
    py = make_env()
    if not py:
        return 1
    ok = subprocess.call([str(py), "-c", "import timesfm, torch"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL) == 0
    if not ok:
        say("2) TimesFM ve PyTorch kuruluyor (birkaç dakika)...")
        run([py, "-m", "pip", "install", "--upgrade", "pip"])
        if run([py, "-m", "pip", "install", PKG]) != 0:
            say("HATA: paket kurulamadı. Şirket proxy'si gerekiyorsa pip ayarınızı kontrol edin.")
            return 1
    else:
        say("2) TimesFM zaten kurulu.")
    if not (MODEL_DIR / "model.safetensors").exists():
        say("3) Model ağırlıkları indiriliyor...")
        if run([py, ROOT / "tahmin_timesfm.py", "--indir", MODEL_DIR]) != 0:
            say("UYARI: Hugging Face'ten indirilemedi (ağ engeli olabilir). Elle indirme:")
            say("  https://huggingface.co/google/timesfm-2.5-200m-pytorch  -> model.safetensors ve config.json")
            say(f"  dosyalarını şu klasöre koyun: {MODEL_DIR}")
            return 1
    else:
        say("3) Model ağırlıkları var.")
    say("4) Deneme tahmini...")
    if run([py, ROOT / "tahmin_timesfm.py", "--test"], cwd=str(ROOT)) != 0:
        say("HATA: deneme tahmini çalışmadı (yukarıdaki mesaja bakın).")
        return 1
    say("")
    say("TimesFM hazır. Bir sonraki eğri çalıştırmasında tahmin ve geri teste otomatik girer")
    say("(panel > Eğri tahmini). Kapatmak için panel > Ayarlar > TimesFM kullan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
