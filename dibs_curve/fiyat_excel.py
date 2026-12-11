"""Fiyat kontrol Excel'i.

Bloomberg Excel eklentisinin BDP formülleriyle, Python'un kullandığı kaynak şelalesinin aynısını
kurar: her seri için ISL1, BGN ve BVAL'in PX_LAST ve LAST_UPDATE_DT değerleri, bunlardan seçilen
kaynak ve fiyat. Python'un seçtiği kaynak ve fiyat da yanına yazılırsa (detail verilirse) her
satırda Excel ile Python karşılaştırılır: AYNI / KAYNAK FARKLI / FİYAT FARKLI.

Formüller dosyaya İngilizce adlarla ve virgülle yazılır (Excel dosya biçimi böyledir); Türkçe
Excel açınca kendisi EĞER, BUGÜN ve noktalı virgül olarak gösterir.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config

PRICE_FMT = "0.000"
DATE_FMT = "DD.MM.YYYY"
DIFF_TOL = 0.0005  # bu kadar fiyat farkı "aynı" sayılır


def _q(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def excel_sec_expr(template: str, isin_ref: str, pcs: str) -> str:
    """'{isin} {pcs} ISIN' + $A5 + ISL1  ->  $A5&" ISL1 ISIN" (Excel birleştirme ifadesi)."""
    out, lit = [], ""
    for part in re.split(r"(\{isin\}|\{pcs\})", template):
        if part == "{isin}":
            if lit:
                out.append(_q(lit))
                lit = ""
            out.append(isin_ref)
        elif part == "{pcs}":
            lit += pcs
        else:
            lit += part
    if lit:
        out.append(_q(lit))
    return "&".join(out)


def _col(n: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(n)


def write_price_check(path, isins: list, cfg: Config, detail: pd.DataFrame | None = None,
                      run_time: dt.datetime | None = None, extra_rows: int = 0) -> Path:
    """Fiyat kontrol çalışma kitabını yazar.

    detail: bbg.fetch_prices_waterfall çıktısı (Python'un seçimi). None ise yalnızca formüller
    (şablon). extra_rows: ISIN girilebilsin diye sona eklenecek boş formüllü satır sayısı."""
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.workbook.properties import CalcProperties

    sources = cfg.sources() or [cfg.static_source]
    with_py = detail is not None and len(detail) > 0
    wb = Workbook()
    ws = wb.active
    ws.title = "Fiyat_Kontrol"
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="DDE7F0")
    pick_fill = PatternFill("solid", fgColor="FFF2CC")
    py_fill = PatternFill("solid", fgColor="E2EFDA")

    # ---- sütun düzeni
    c = 1
    COL = {"isin": c, "ad": c + 1}
    c += 2
    src_cols = {}
    for pcs in sources:
        src_cols[pcs] = (c, c + 1, c + 2)  # (güncelleme, PX_LAST, PX_MID)
        c += 3
    COL["kaynak"], COL["fiyat"], COL["tarih"] = c, c + 1, c + 2
    c += 3
    if with_py:
        COL["py_kaynak"], COL["py_fiyat"], COL["py_tarih"], COL["fark"], COL["durum"] = range(c, c + 5)
        c += 5
    ncol = c - 1

    # ---- üst bilgi
    rule = " -> ".join(f"{p} (bugün güncellendiyse)" for p in sources[:-1]) + f" -> {sources[-1]}"
    ws["A1"], ws["A1"].font = "Bugün", bold
    ws["B1"] = "=TODAY()"
    ws["B1"].number_format = DATE_FMT
    ws["C1"] = f"Kural: {rule}. Fiyat = seçilen kaynağın PX_LAST'ı (kaynak PX_LAST vermiyorsa PX_MID)."
    ws["A2"], ws["A2"].font = "Python verisi", bold
    if with_py:
        ws["B2"] = (run_time or dt.datetime.now()).strftime("%d.%m.%Y %H:%M")
        ws["C2"] = ("Python sütunları bu saatte çekildi. Excel'i aynı gün açın; arada ISL1'de işlem olduysa "
                    "küçük fiyat farkı normaldir. #NAME? görürseniz Bloomberg sekmesi > Refresh Workbooks.")
    else:
        ws["B2"] = "yok (şablon)"
        ws["C2"] = ("A sütununa ISIN yazın/yapıştırın; diğer sütunlar Bloomberg'den dolar. #NAME? görürseniz "
                    "Bloomberg sekmesi > Refresh Workbooks.")

    # ---- başlıklar (3: grup, 4: alan)
    hdr = 4
    for pcs, (cu, cp, cm) in src_cols.items():
        ws.cell(3, cu, pcs).font = bold
        ws.merge_cells(start_row=3, start_column=cu, end_row=3, end_column=cm)
        ws.cell(hdr, cu, "son güncelleme")
        ws.cell(hdr, cp, "PX_LAST")
        ws.cell(hdr, cm, "PX_MID")
    ws.cell(3, COL["kaynak"], "Excel'in seçimi").font = bold
    ws.merge_cells(start_row=3, start_column=COL["kaynak"], end_row=3, end_column=COL["tarih"])
    ws.cell(hdr, COL["isin"], "ISIN")
    ws.cell(hdr, COL["ad"], "Ad")
    ws.cell(hdr, COL["kaynak"], "kaynak")
    ws.cell(hdr, COL["fiyat"], "fiyat")
    ws.cell(hdr, COL["tarih"], "fiyat tarihi")
    if with_py:
        ws.cell(3, COL["py_kaynak"], "Python'un seçimi").font = bold
        ws.merge_cells(start_row=3, start_column=COL["py_kaynak"], end_row=3, end_column=COL["py_tarih"])
        ws.cell(3, COL["fark"], "Karşılaştırma").font = bold
        ws.merge_cells(start_row=3, start_column=COL["fark"], end_row=3, end_column=COL["durum"])
        ws.cell(hdr, COL["py_kaynak"], "kaynak")
        ws.cell(hdr, COL["py_fiyat"], "fiyat")
        ws.cell(hdr, COL["py_tarih"], "fiyat tarihi")
        ws.cell(hdr, COL["fark"], "fark (Excel-Python)")
        ws.cell(hdr, COL["durum"], "durum")
    for j in range(1, ncol + 1):
        cell = ws.cell(hdr, j)
        cell.font, cell.fill = bold, head_fill
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.cell(3, j).alignment = Alignment(horizontal="center")

    # ---- satırlar
    py = detail.set_index("isin") if with_py else None
    isins = list(isins)
    n = len(isins) + max(int(extra_rows), 0)
    for k in range(n):
        r = hdr + 1 + k
        A = f"$A{r}"
        ws.cell(r, COL["isin"], isins[k] if k < len(isins) else None)
        sec_static = excel_sec_expr(cfg.sec_template, A, cfg.static_source or sources[0])
        ws.cell(r, COL["ad"], f'=IF({A}="","",BDP({sec_static},"NAME"))')
        for pcs, (cu, cp, cm) in src_cols.items():
            sec = excel_sec_expr(cfg.sec_template, A, pcs)
            ws.cell(r, cu, f'=IF({A}="","",BDP({sec},"LAST_UPDATE_DT"))').number_format = DATE_FMT
            ws.cell(r, cp, f'=IF({A}="","",BDP({sec},"PX_LAST"))').number_format = PRICE_FMT
            ws.cell(r, cm, f'=IF({A}="","",BDP({sec},"PX_MID"))').number_format = PRICE_FMT

        def has(pcs):  # kaynağın fiyatı var mı (PX_LAST ya da PX_MID)
            _, cp, cm = src_cols[pcs]
            return f"OR(ISNUMBER({_col(cp)}{r}),ISNUMBER({_col(cm)}{r}))"

        def pxe(pcs):  # kaynağın fiyatı: PX_LAST, yoksa PX_MID
            _, cp, cm = src_cols[pcs]
            return f"IF(ISNUMBER({_col(cp)}{r}),{_col(cp)}{r},{_col(cm)}{r})"
        # kaynak: bugün güncellenmiş ve fiyatı olan ilk kaynak; yoksa sonuncu (fiyatı varsa)
        others = ",".join(has(q) for q in sources[:-1]) or "FALSE"
        expr = f'IF({has(sources[-1])},"{sources[-1]}",IF(OR({others}),"BAYAT","YOK"))'
        for pcs in reversed(sources[:-1]):
            cu = src_cols[pcs][0]
            fresh = f"AND({has(pcs)},IFERROR(INT({_col(cu)}{r}*1),0)=$B$1)"
            expr = f'IF({fresh},"{pcs}",{expr})'
        ws.cell(r, COL["kaynak"], f'=IF({A}="","",{expr})').fill = pick_fill
        K = f"{_col(COL['kaynak'])}{r}"
        px, dd = '""', '""'
        for pcs in reversed(sources):
            cu = src_cols[pcs][0]
            px = f'IF({K}="{pcs}",{pxe(pcs)},{px})'
            dd = f'IF({K}="{pcs}",{_col(cu)}{r},{dd})'
        cf = ws.cell(r, COL["fiyat"], f'=IF({A}="","",{px})')
        cf.number_format, cf.fill = PRICE_FMT, pick_fill
        ct = ws.cell(r, COL["tarih"], f'=IF({A}="","",{dd})')
        ct.number_format, ct.fill = DATE_FMT, pick_fill
        if with_py:
            isin = isins[k] if k < len(isins) else None
            p = py.loc[isin] if isin is not None and isin in py.index else None
            if isinstance(p, pd.DataFrame):
                p = p.iloc[0]
            if p is not None:
                ws.cell(r, COL["py_kaynak"], str(p["kaynak"]))
                v = p["fiyat"]
                ws.cell(r, COL["py_fiyat"], float(v) if v is not None and np.isfinite(float(v)) else None)
                fd = p.get("fiyat_tarihi")
                ws.cell(r, COL["py_tarih"], pd.Timestamp(fd).to_pydatetime() if fd is not None and fd == fd else None)
            for key in ("py_kaynak", "py_fiyat", "py_tarih"):
                ws.cell(r, COL[key]).fill = py_fill
            ws.cell(r, COL["py_fiyat"]).number_format = PRICE_FMT
            ws.cell(r, COL["py_tarih"]).number_format = DATE_FMT
            J, M = f"{_col(COL['fiyat'])}{r}", f"{_col(COL['py_fiyat'])}{r}"
            L, O = f"{_col(COL['py_kaynak'])}{r}", f"{_col(COL['fark'])}{r}"
            ws.cell(r, COL["fark"], f'=IF(AND(ISNUMBER({J}),ISNUMBER({M})),{J}-{M},"")').number_format = PRICE_FMT
            ws.cell(r, COL["durum"],
                    f'=IF(OR({A}="",{L}=""),"",IF({K}<>{L},"KAYNAK FARKLI",IF(OR({K}="BAYAT",{K}="YOK"),{K},'
                    f'IF(ISNUMBER({O}),IF(ABS({O})<{DIFF_TOL},"AYNI","FİYAT FARKLI"),"FİYAT YOK"))))')

    last_row = hdr + max(n, 1)
    if with_py:
        D = _col(COL["durum"])
        rng = f"{D}{hdr + 1}:{D}{last_row}"
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f'{D}{hdr + 1}="AYNI"'],
                                                       fill=PatternFill("solid", fgColor="C6EFCE")))
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f'OR({D}{hdr + 1}="BAYAT",{D}{hdr + 1}="YOK")'],
                                                       fill=PatternFill("solid", fgColor="FFEB9C")))
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f'AND({D}{hdr + 1}<>"",{D}{hdr + 1}<>"AYNI")'],
                                                       fill=PatternFill("solid", fgColor="FFC7CE")))
    K = _col(COL["kaynak"])
    ws.conditional_formatting.add(f"{K}{hdr + 1}:{K}{last_row}",
                                  FormulaRule(formula=[f'{K}{hdr + 1}="YOK"'], font=Font(color="C00000", bold=True)))
    ws.conditional_formatting.add(f"{K}{hdr + 1}:{K}{last_row}",
                                  FormulaRule(formula=[f'{K}{hdr + 1}="BAYAT"'], font=Font(color="C65911", bold=True)))

    widths = {COL["isin"]: 15, COL["ad"]: 24}
    for j in range(1, ncol + 1):
        ws.column_dimensions[_col(j)].width = widths.get(j, 13)
    ws.column_dimensions[_col(COL["durum"] if with_py else COL["tarih"])].width = 16
    ws.freeze_panes = ws.cell(hdr + 1, 3)
    ws.row_dimensions[hdr].height = 30

    # ---- Python'un kaynak bazında gördükleri
    if with_py:
        ws2 = wb.create_sheet("Python_Detay")
        cols = list(detail.columns)
        for j, name in enumerate(cols, 1):
            cell = ws2.cell(1, j, name)
            cell.font, cell.fill = bold, head_fill
        for i, row in enumerate(detail.itertuples(index=False), 2):
            for j, v in enumerate(row, 1):
                if v is None or (isinstance(v, float) and not np.isfinite(v)):
                    continue
                if isinstance(v, (dt.date, pd.Timestamp)):
                    v = pd.Timestamp(v).to_pydatetime()
                    ws2.cell(i, j, v).number_format = DATE_FMT
                elif isinstance(v, (int, float, np.integer, np.floating)):
                    ws2.cell(i, j, float(v)).number_format = PRICE_FMT
                else:
                    ws2.cell(i, j, str(v))
        for j, name in enumerate(cols, 1):
            ws2.column_dimensions[_col(j)].width = 60 if name == "neden" else 14
        ws2.freeze_panes = "B2"

    # ---- açıklama
    ws3 = wb.create_sheet("Açıklama")
    lines = [
        "FİYAT KONTROLÜ — nasıl çalışır",
        "",
        f"Kural (Python ile aynı): {rule}.",
        "Bir kaynak 'bugün güncellenmiş' sayılır: LAST_UPDATE_DT = bugün (B1 hücresi) ve fiyatı dolu.",
        "Fiyat = PX_LAST; kaynak PX_LAST yayımlamıyorsa (bazı kaynaklar yalnızca alış/orta/satış verir) PX_MID.",
        f"Hiçbiri bugün güncellenmemişse {sources[-1]} alınır (tarihine bakılmaz).",
        f"{sources[-1]} da boşsa: diğer kaynaklarda eski fiyat varsa 'BAYAT', hiç fiyat yoksa 'YOK'. Bu seriler",
        "bugünkü eğriye girmez; model adil fiyatlarını eğri + spread geçmişinden hesaplar (dibs_egri raporu,",
        "LikitOlmayan sayfası). Eski fiyatları ve tarihleri satırdaki kaynak sütunlarında görünür;",
        f"{sources[-1]} hücresindeki '#N/A ...' metni neden boş olduğunu söyler (ör. Field Not Applicable).",
        f"Bloomberg kimliği: {cfg.sec_template!r} (settings.py > sec_template). Örnek: "
        f"{cfg.sec_template.format(isin='TRB100227T13', pcs=sources[0])}",
        "",
        "Kullanım",
        "1) Bu dosyayı Bloomberg Terminal'in açık olduğu bilgisayarda Excel ile açın.",
        "2) Formüller kendiliğinden dolmazsa: Bloomberg sekmesi > Refresh Workbooks (ya da Ctrl+Alt+F9).",
        "   Hâlâ #NAME? görüyorsanız Ctrl+H ile '=' karakterini '=' ile değiştirin (formüller yeniden girilir).",
        "3) Şablonda A sütununa ISIN yazın/yapıştırın; satır formülleri aşağıya kopyalanabilir.",
        "4) Python'un çıktısında son sütun 'durum': AYNI = Python ile Excel aynı kaynağı ve fiyatı seçti.",
        "   KAYNAK FARKLI / FİYAT FARKLI satırlarını kontrol edin (gün içinde fiyat değiştiyse fark normal).",
        "5) B1'e geçmiş bir tarih yazarak kuralın o tarihe göre nasıl seçeceğini de görebilirsiniz",
        "   (BDP fiyatları yine bugünün fiyatıdır).",
        "",
        "Python_Detay sayfası: Python'un çalıştığı anda her kaynaktan gördüğü değerler ve seçim nedeni.",
    ]
    for i, t in enumerate(lines, 1):
        ws3.cell(i, 1, t).font = bold if i == 1 or t in ("Kullanım",) else Font()
    ws3.column_dimensions["A"].width = 110

    wb.calculation = CalcProperties(fullCalcOnLoad=True)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
