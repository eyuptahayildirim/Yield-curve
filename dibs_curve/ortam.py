"""Python ortamı yardımcıları (yalnızca standart kütüphane; numpy vb. gerektirmez).

Kurulum betiği ve kontrol.py bunları kullanır:
  * eksik_paketler()      requirements.txt'teki paketlerden eksik ya da çok eski olanlar
  * pip_ile_degisenler()  Anaconda'nın kendi kurduğu sürümü pip ile değiştirilmiş paketler
                          (örneğin eski bir kurulum numpy'ı 1.21'den 2.x'e yükselttiyse)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    from importlib.metadata import PackageNotFoundError, version as _dist_version
except ImportError:  # pragma: no cover - Python < 3.8
    _dist_version = None
    PackageNotFoundError = Exception

# requirements.txt'teki paketler ve conda'daki karşılıkları (matplotlib'in asıl paketi matplotlib-base)
CONDA_NAMES = {
    "numpy": ["numpy", "numpy-base"],
    "scipy": ["scipy"],
    "pandas": ["pandas"],
    "matplotlib": ["matplotlib-base", "matplotlib"],
    "openpyxl": ["openpyxl"],
    "python-dateutil": ["python-dateutil"],
}


def version_tuple(v: str) -> tuple:
    """'1.21.5' -> (1, 21, 5); '2.0.0rc1' -> (2, 0, 0)."""
    parts = []
    for p in v.split(".")[:3]:
        m = re.match(r"\d+", p)
        if not m:
            break
        parts.append(int(m.group()))
    return tuple(parts)


def installed_version(dist: str) -> str | None:
    if _dist_version is None:
        return None
    try:
        return _dist_version(dist)
    except PackageNotFoundError:
        return None
    except Exception:
        return None


def read_requirements(path: Path) -> list[tuple[str, str]]:
    """'numpy>=1.21' satırlarından [(numpy, 1.21), ...]."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)\s*>=\s*([0-9][0-9A-Za-z.]*)$", line)
        if m:
            out.append((m.group(1), m.group(2)))
        else:
            out.append((line, ""))
    return out


def eksik_paketler(req_file: Path) -> list[tuple[str, str, str | None]]:
    """[(paket, gereken en düşük sürüm, kurulu sürüm ya da None)] — yalnızca eksik/eski olanlar."""
    out = []
    for name, need in read_requirements(req_file):
        have = installed_version(name)
        if have is None or (need and version_tuple(have) < version_tuple(need)):
            out.append((name, need, have))
    return out


def conda_prefix() -> Path | None:
    """Bu Python bir conda/Anaconda ortamındaysa ortamın klasörü."""
    p = Path(sys.prefix)
    return p if (p / "conda-meta").is_dir() else None


def conda_original_versions(prefix: Path | None = None) -> dict[str, str]:
    """conda-meta kayıtlarından {conda paket adı: conda'nın kurduğu sürüm}."""
    prefix = prefix or conda_prefix()
    if prefix is None:
        return {}
    meta = prefix / "conda-meta"
    wanted = {n for names in CONDA_NAMES.values() for n in names}
    out = {}
    for f in meta.glob("*.json"):
        stem = f.name
        if not any(stem.startswith(n + "-") for n in wanted):
            continue
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        name, ver = rec.get("name"), rec.get("version")
        if name in wanted and ver:
            out[name] = str(ver)
    return out


def pip_ile_degisenler(prefix: Path | None = None) -> list[tuple[str, str, str]]:
    """[(paket, Anaconda'nın kurduğu sürüm, şu an kurulu sürüm)] — sürümü sonradan değişmiş olanlar."""
    orig = conda_original_versions(prefix)
    if not orig:
        return []
    out = []
    for dist, conda_names in CONDA_NAMES.items():
        conda_ver = next((orig[n] for n in conda_names if n in orig), None)
        have = installed_version(dist)
        if conda_ver and have and version_tuple(conda_ver) != version_tuple(have):
            out.append((dist, conda_ver, have))
    return out


def geri_alma_komutu(changes: list[tuple[str, str, str]], python: str | None = None) -> str:
    python = python or sys.executable
    pins = " ".join(f"{d}=={v}" for d, v, _ in changes)
    return f'"{python}" -m pip install {pins}'
