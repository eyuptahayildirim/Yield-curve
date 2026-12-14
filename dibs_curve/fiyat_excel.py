"""Fiyat kontrol Excel'i.

Bloomberg Excel eklentisinin BDP formülleriyle, Python'un kullandığı kaynak şelalesinin aynısını
kurar: her seri için ISL1, BGN ve BVAL'in PX_LAST ve LAST_UPDATE_DT değerleri, bunlardan seçilen
kaynak ve fiyat. Python'un seçtiği kaynak ve fiyat da yanına yazılırsa (detail verilirse) her
satırda Excel ile Python karşılaştırılır: AYNI / KAYNAK FARKLI / FİYAT FARKLI.

Formüller dosyaya İngilizce adlarla ve virgülle yazılır (Excel dosya biçimi böyledir); Türkçe
Excel açınca kendisi EĞER, BUGÜN, İŞGÜNÜ ve noktalı virgül olarak gösterir.

"Güncel" sayılan gün B1'deki fiyat günüdür: bugün iş günüyse bugün, hafta sonu/tatilde son iş günü
(=İŞGÜNÜ(BUGÜN()+1;-1;Tatiller)). D1 valör: fiyat günü + valör gecikmesi (T+1), en erken sonraki ilk iş günü.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config, fill_template

LAYOUT_VERSION = "dibs-fiyat-kontrol-v5"  # dosya özelliklerinde (keywords); şablon düzeni değişince artar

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
    COL = {"isin": c, "isin_kodu": c + 1, "ad": c + 2}
    c += 3
    src_cols = {}
    for pcs in sources:
        src_cols[pcs] = (c + 1, c + 2, c + 3)  # (güncelleme, PX_LAST, PX_MID); c = kimlik sütunu
        c += 4
    COL["kaynak"], COL["fiyat"], COL["tarih"] = c, c + 1, c + 2
    c += 3
    if with_py:
        COL["py_kaynak"], COL["py_fiyat"], COL["py_tarih"], COL["fark"], COL["durum"], COL["py_not"] = range(c, c + 6)
        c += 6
    ncol = c - 1

    kim_col = {pcs: src_cols[pcs][0] - 1 for pcs in sources}  # kaynak başına Bloomberg kimliği sütunu
    excel_tpl = getattr(cfg, "excel_sec_template", None) or cfg.sec_template

    # ---- üst bilgi
    from .takvim import get_calendar

    cal = get_calendar()
    rule = " -> ".join(f"{p} (fiyat günü güncellendiyse)" for p in sources[:-1]) + f" -> {sources[-1]}"
    hol = [d for d in cal.full]
    H = f"Tatiller!$A$2:$A${1 + max(len(hol), 1)}"
    lag = int(getattr(cfg, "settle_lag_days", 0) or 0)
    ws["A1"], ws["A1"].font = "Fiyat günü", bold
    ws["B1"] = f"=WORKDAY(TODAY()+1,-1,{H})"
    ws["B1"].number_format = DATE_FMT
    ws["C1"], ws["C1"].font = "Valör", bold
    ws["D1"] = f"=MAX(WORKDAY(TODAY()-1,1,{H}),WORKDAY(B1,{lag},{H}))"  # fiyat günü + T+lag, en erken ilk iş günü
    ws["D1"].number_format = DATE_FMT
    ws["E1"] = (f"Kural: {rule}. Fiyat günü (B1) = bugün iş günüyse bugün, hafta sonu/tatilde son iş günü; "
                f"LAST_UPDATE_DT bu günse kaynak güncel, eskiyse sonraki kaynağa geçilir. Fiyat = seçilen "
                f"kaynağın PX_LAST'ı (vermiyorsa PX_MID). Tatiller sayfası panelin Takvim sayfasından gelir.")
    # Bloomberg kimlik kalıbı: tek hücre; değiştirilirse bütün formüller ona göre çeker
    ws["A2"], ws["A2"].font = "Kimlik biçimi", bold
    ws["B2"] = excel_tpl
    ws["B2"].font = Font(bold=True, color="1F4E79")
    ws["B2"].fill = PatternFill("solid", fgColor="FFFF99")
    ws["C2"] = ("<- Bloomberg kimliği bu kalıpla kurulur: {id} = A sütunu (BOND.xlsx'teki kimlik, ör. YN434207), "
                "{pcs} = kaynak (ISL1/BGN/BVAL). Örnek: YN434207@BVAL Corp. Excel'inizde başka biçim çalışıyorsa "
                "yalnızca B2'yi değiştirin.")
    ws["A3"], ws["A3"].font = "Python verisi", bold
    if with_py:
        ws["B3"] = (run_time or dt.datetime.now()).strftime("%d.%m.%Y %H:%M")
        ws["C3"] = ("Python sütunları bu saatte çekildi. Excel'i aynı gün açın; arada ISL1'de işlem olduysa "
                    "küçük fiyat farkı normaldir. #NAME? görürseniz Açıklama sayfasına bakın.")
    else:
        ws["B3"] = "yok (şablon)"
        ws["C3"] = ("A sütununa ISIN yazın/yapıştırın; diğer sütunlar Bloomberg'den dolar. #NAME? görürseniz "
                    "Açıklama sayfasına bakın.")

    # ---- başlıklar (4: grup, 5: alan)
    grp, hdr = 4, 5
    for pcs, (cu, cp, cm) in src_cols.items():
        ws.cell(grp, kim_col[pcs], pcs).font = bold
        ws.merge_cells(start_row=grp, start_column=kim_col[pcs], end_row=grp, end_column=cm)
        ws.cell(hdr, kim_col[pcs], "kimlik")
        ws.cell(hdr, cu, "son güncelleme")
        ws.cell(hdr, cp, "PX_LAST")
        ws.cell(hdr, cm, "PX_MID")
    ws.cell(grp, COL["kaynak"], "Excel'in seçimi").font = bold
    ws.merge_cells(start_row=grp, start_column=COL["kaynak"], end_row=grp, end_column=COL["tarih"])
    ws.cell(hdr, COL["isin"], "Kimlik (BOND.xlsx)")
    ws.cell(hdr, COL["isin_kodu"], "ISIN")
    ws.cell(hdr, COL["ad"], "Ad")
    ws.cell(hdr, COL["kaynak"], "kaynak")
    ws.cell(hdr, COL["fiyat"], "fiyat")
    ws.cell(hdr, COL["tarih"], "fiyat tarihi")
    if with_py:
        ws.cell(grp, COL["py_kaynak"], "Python'un seçimi").font = bold
        ws.merge_cells(start_row=grp, start_column=COL["py_kaynak"], end_row=grp, end_column=COL["py_tarih"])
        ws.cell(grp, COL["fark"], "Karşılaştırma").font = bold
        ws.merge_cells(start_row=grp, start_column=COL["fark"], end_row=grp, end_column=COL["durum"])
        ws.cell(hdr, COL["py_kaynak"], "kaynak")
        ws.cell(hdr, COL["py_fiyat"], "fiyat")
        ws.cell(hdr, COL["py_tarih"], "fiyat tarihi")
        ws.cell(hdr, COL["fark"], "fark (Excel-Python)")
        ws.cell(hdr, COL["durum"], "durum")
        ws.cell(hdr, COL["py_not"], "not (Python)")
    for j in range(1, ncol + 1):
        cell = ws.cell(hdr, j)
        cell.font, cell.fill = bold, head_fill
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
        ws.cell(grp, j).alignment = Alignment(horizontal="center")

    # ---- satırlar
    py = detail.set_index("isin") if with_py else None
    isins = list(isins)
    n = len(isins) + max(int(extra_rows), 0)
    for k in range(n):
        r = hdr + 1 + k
        A = f"$A{r}"
        ws.cell(r, COL["isin"], cfg.ident(isins[k]) if k < len(isins) else None)
        for pcs, (cu, cp, cm) in src_cols.items():
            # kimlik hücresi: B2'deki kalıptan, ör. "TRT061228T16 BGN ISIN"
            ws.cell(r, kim_col[pcs], f'=IF({A}="","",SUBSTITUTE(SUBSTITUTE(SUBSTITUTE($B$2,"{{id}}",{A}),'
                                     f'"{{isin}}",{A}),"{{pcs}}","{pcs}"))')
            sec = f"{_col(kim_col[pcs])}{r}"
            ws.cell(r, cu, f'=IF({A}="","",BDP({sec},"LAST_UPDATE_DT"))').number_format = DATE_FMT
            ws.cell(r, cp, f'=IF({A}="","",BDP({sec},"PX_LAST"))').number_format = PRICE_FMT
            ws.cell(r, cm, f'=IF({A}="","",BDP({sec},"PX_MID"))').number_format = PRICE_FMT
        st = cfg.static_source if cfg.static_source in kim_col else sources[0]
        ws.cell(r, COL["ad"], f'=IF({A}="","",BDP({_col(kim_col[st])}{r},"NAME"))')
        ws.cell(r, COL["isin_kodu"], f'=IF({A}="","",BDP({_col(kim_col[st])}{r},"ID_ISIN"))')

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
                if str(p.get("kotasyon", "")) == "basit faiz":
                    mp = p.get("modelin_fiyatı")
                    ws.cell(r, COL["py_not"], f"kaynak basit faiz veriyor (%{float(v):.2f}); model fiyatı "
                                              f"{float(mp):.3f}" if mp is not None and mp == mp else
                                              "kaynak basit faiz veriyor")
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

    widths = {COL["isin"]: 16, COL["isin_kodu"]: 15, COL["ad"]: 24, **{kim_col[p_]: 22 for p_ in sources}}
    if with_py:
        widths[COL["py_not"]] = 44
    for j in range(1, ncol + 1):
        ws.column_dimensions[_col(j)].width = widths.get(j, 13)
    ws.column_dimensions[_col(COL["durum"] if with_py else COL["tarih"])].width = 16
    ws.freeze_panes = ws.cell(hdr + 1, 3)
    ws.row_dimensions[hdr].height = 30
    ws.column_dimensions["B"].width = max(ws.column_dimensions["B"].width or 0, 24)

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

    # ---- tatiller (İŞGÜNÜ formülleri için; yalnız tam gün tatiller)
    wsh = wb.create_sheet("Tatiller")
    wsh["A1"], wsh["B1"] = "tarih", "açıklama"
    wsh["A1"].font = wsh["B1"].font = bold
    for i, d in enumerate(hol, 2):
        wsh.cell(i, 1, dt.datetime(d.year, d.month, d.day)).number_format = DATE_FMT
        wsh.cell(i, 2, cal.holiday_name(d) or "")
    wsh.column_dimensions["A"].width = 13
    wsh.column_dimensions["B"].width = 50

    # ---- açıklama
    ws3 = wb.create_sheet("Açıklama")
    lines = [
        "FİYAT KONTROLÜ — nasıl çalışır",
        "",
        f"Kural (Python ile aynı): {rule}.",
        "Bir kaynak 'güncel' sayılır: LAST_UPDATE_DT = fiyat günü (B1) ve fiyatı dolu. Fiyat günü bugün iş",
        "günüyse bugün; cumartesi/pazar ya da tatilde son iş günü (hafta sonu çalışırken fiyatlar cumadan kalır).",
        "D1 valör: fiyat günü + valör gecikmesi iş günü (T+1: pazartesi -> salı; cumartesi/pazar -> pazartesi; pazartesi tatilse salı).",
        "Fiyat = PX_LAST; kaynak PX_LAST yayımlamıyorsa (bazı kaynaklar yalnızca alış/orta/satış verir) PX_MID.",
        f"Hiçbiri fiyat gününde güncellenmemişse {sources[-1]} alınır (tarihine bakılmaz).",
        "Bonolarda bazı kaynaklar (ör. ISL1) fiyat yerine basit faiz verir (34,00 = %34). Python bunu tanıyıp",
        "fiyata çevirir: fiyat = 100 / (1 + faiz × gün / 365); 'not (Python)' sütununda yazar. Karşılaştırma ham",
        "PX_LAST ile yapılır.",
        f"{sources[-1]} da boşsa: diğer kaynaklarda eski fiyat varsa 'BAYAT', hiç fiyat yoksa 'YOK'. Bu seriler",
        "bugünkü eğriye girmez; model adil fiyatlarını eğri + spread geçmişinden hesaplar (dibs_egri raporu,",
        "LikitOlmayan sayfası). Eski fiyatları ve tarihleri satırdaki kaynak sütunlarında görünür;",
        f"{sources[-1]} hücresindeki '#N/A ...' metni neden boş olduğunu söyler (ör. Field Not Applicable).",
        f"Bloomberg kimliği: B2 hücresindeki kalıp ({excel_tpl!r}; settings.py > excel_sec_template). Örnek: "
        f"{fill_template(excel_tpl, 'YN434207', sources[-1])}",
        "",
        "Kullanım",
        "1) Bu dosyayı Bloomberg Terminal'in açık olduğu bilgisayarda Excel ile açın.",
        "2) Formüller kendiliğinden dolmazsa: Bloomberg sekmesi > Refresh Workbooks (ya da Ctrl+Alt+F9).",
        "   Hâlâ #NAME? görüyorsanız: Ctrl+H (Bul ve Değiştir) > Aranan: =  Yeni değer: =  > Tümünü Değiştir.",
        "   Bu, bütün formülleri Excel'e yeniden yazdırır; Bloomberg eklentisi BDP'yi tanır ve veri gelir.",
        "   Kimlikler B2'deki kalıpla kurulur (her kaynak için 'kimlik' sütununda görünür). Bir kaynak hiç",
        "   gelmiyorsa o sütundaki kimliği Terminal'de deneyin; Excel'inizde çalışan biçimi B2'ye yazın.",
        "3) Şablonda A sütununa Bloomberg kimliklerini (BOND.xlsx'teki gibi, ör. YN434207) yazın/yapıştırın.",
        "4) Python'un çıktısında son sütun 'durum': AYNI = Python ile Excel aynı kaynağı ve fiyatı seçti.",
        "   KAYNAK FARKLI / FİYAT FARKLI satırlarını kontrol edin (gün içinde fiyat değiştiyse fark normal).",
        "5) B1'e geçmiş bir tarih yazarak kuralın o tarihe göre nasıl seçeceğini de görebilirsiniz",
        "   (BDP fiyatları yine bugünün fiyatıdır).",
        "6) Tatiller sayfası çalıştırma anındaki takvimdir (panel > Takvim). Yeni tatil ekleyince fiyat kontrolünü",
        "   yeniden üretin.",
        "",
        "Python_Detay sayfası: Python'un çalıştığı anda her kaynaktan gördüğü değerler ve seçim nedeni.",
    ]
    for i, t in enumerate(lines, 1):
        ws3.cell(i, 1, t).font = bold if i == 1 or t in ("Kullanım",) else Font()
    ws3.column_dimensions["A"].width = 110

    wb.calculation = CalcProperties(fullCalcOnLoad=True)
    wb.properties.keywords = LAYOUT_VERSION
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path
