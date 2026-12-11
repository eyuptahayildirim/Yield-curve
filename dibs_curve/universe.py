"""Evren (hangi kâğıtlar): kurulum klasöründeki BOND.xlsx ya da universe.csv.

BOND.xlsx varsa: ilk sayfanın A sütunu (A1 başlık) Bloomberg kimlikleridir, ör. YN434207.
Bloomberg'den bu kimliklerle çekilir: "YN434207@BVAL Corp". Model içeride ISIN'le çalışır
(events.csv'deki TCMB alımları ISIN'le); ISIN'ler Bloomberg'in ID_ISIN alanından bulunur
(bbg.resolve_ids).
BOND.xlsx yoksa: universe.csv, her satırda bir ISIN.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOND_FILE = ROOT / "BOND.xlsx"
UNIVERSE_FILE = ROOT / "universe.csv"


def _clean_id(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    if not s:
        return ""
    # "YN434207 Corp" ya da "YN434207@BGN Corp" yazılmışsa yalnızca kimlik
    return s.split("@")[0].split()[0]


def read_bond_xlsx(path: Path = BOND_FILE) -> list:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except PermissionError as e:
        raise PermissionError(f"{path.name} okunamadı — Excel'de açıksa kapatıp tekrar deneyin.") from e
    try:
        ws = wb.worksheets[0]
        ids = []
        for row in ws.iter_rows(min_row=2, max_col=1, values_only=True):
            s = _clean_id(row[0] if row else None)
            if s and s not in ids:
                ids.append(s)
        return ids
    finally:
        wb.close()


def read_universe_csv(path: Path = UNIVERSE_FILE) -> list:
    lines = [l.strip().split(",")[0] for l in Path(path).read_text(encoding="utf-8").splitlines()]
    return [l for l in lines if l and l.lower() not in ("isin", "id") and not l.startswith("#")]


def universe_source() -> str:
    return BOND_FILE.name if BOND_FILE.exists() else UNIVERSE_FILE.name


def load_universe() -> list:
    """BOND.xlsx varsa ondaki Bloomberg kimlikleri, yoksa universe.csv'deki ISIN'ler."""
    if BOND_FILE.exists():
        return read_bond_xlsx(BOND_FILE)
    if UNIVERSE_FILE.exists():
        return read_universe_csv(UNIVERSE_FILE)
    raise FileNotFoundError(f"{BOND_FILE.name} ya da {UNIVERSE_FILE.name} bulunamadı. Kurulum klasörüne BOND.xlsx "
                            "koyun (A sütunu Bloomberg kimlikleri, A1 başlık).")
