"""정리 결과 — 반영 전에 보여 줄 요약, 확인이 필요한 것, 정리 엑셀."""
import datetime
from collections import Counter
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import reader

DATA_SHEET = "정리"
COLUMNS = (   # (머리글, 값, 너비)
    ("처방월", lambda k: k.line.rx_month, 10),
    ("정산월", lambda k: k.line.input_month, 10),
    ("거래처", lambda k: k.line.hospital, 26),
    ("사업자번호", lambda k: k.line.biz, 13),
    ("담당자", lambda k: k.manager, 15),
    ("정산담당자", lambda k: k.settle_manager, 15),
    ("정산처", lambda k: k.line.pharma, 24),
    ("보험코드", lambda k: k.line.code, 12),
    ("제품", lambda k: k.line.product, 46),
    ("단가", lambda k: k.line.price, 9),
    ("수량(원외)", lambda k: k.line.qty_out, 11),
    ("수량(원내)", lambda k: k.line.qty_in, 11),
    ("금액", lambda k: k.line.amount, 13),
)


def monthly(linked):
    """처방월별 [(처방월, 병원 수, 줄 수, 총금액)] — 오래된 달부터."""
    months = {}
    for k in linked:
        hos, n, amt = months.get(k.line.rx_month, (set(), 0, 0.0))
        hos.add(k.line.biz or k.line.hospital)
        months[k.line.rx_month] = (hos, n + 1, amt + k.line.amount)
    return [(m, len(h), n, a) for m, (h, n, a) in sorted(months.items())]


def checks(raw, linked, book):
    """확인이 필요한 것 [(구분, 내용, 줄 수, 금액)]. 비어 있으면 확인할 것이 없다."""
    out, groups = [], {}
    for k in linked:
        if not k.issue:
            continue
        x = k.line
        what = f"{x.hospital} ({x.biz or '사업자번호 없음'})"
        if k.manager:                                     # 품목 하나만 못 정한 경우
            what += f" · {x.code} {x.product}"
        n, amt = groups.get((k.issue, what), (0, 0.0))
        groups[(k.issue, what)] = (n + 1, amt + x.amount)
    out += [(issue, what, n, amt) for (issue, what), (n, amt) in sorted(groups.items(), key=lambda g: -g[1][1])]
    for biz, name, used, other in book.conflicts:
        out.append(("담당자 시트에 같은 거래처가 두 담당자", f"{name} ({biz}): {used} 사용, 아래 줄은 {other}", None, None))
    status = Counter(k.line.status for k in linked if k.line.status not in ("", reader.NORMAL_STATUS))
    for s, n in status.items():
        amt = sum(k.line.amount for k in linked if k.line.status == s)
        out.append(("처방전상태가 '등록'이 아님(결과에 포함됨)", s, n, amt))
    out += [("읽지 못한 줄(결과에서 빠짐)", f"원본 {row}행: {why}", 1, None) for row, why in raw.problems]
    return out


def free_path(folder, today=None):
    """처방정리_(yymmdd).xlsx — 있으면 b, c … 를 붙여 덮어쓰지 않는다."""
    day = (today or datetime.date.today()).strftime("%y%m%d")
    for suffix in [""] + [chr(c) for c in range(ord("b"), ord("z") + 1)]:
        p = Path(folder) / f"처방정리_({day}{suffix}).xlsx"
        if not p.exists():
            return p
    raise FileExistsError(f"오늘 날짜의 결과 파일이 너무 많습니다: {folder}")


def _sheet(ws, header, rows, widths, number_cols=()):
    ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(horizontal="center")
    for i in number_cols:
        for (c,) in ws.iter_rows(min_row=2, min_col=i, max_col=i):
            c.number_format = "#,##0.##" if c.value is not None and c.value % 1 else "#,##0"
    ws.freeze_panes = "A2"


def write(path, raw, linked, book):
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"같은 이름의 파일이 이미 있습니다: {path}")
    wb = Workbook()
    ws = wb.active
    ws.title = "요약"
    _sheet(ws, ("처방월", "병원 수", "줄 수", "총금액"), monthly(linked), (12, 10, 10, 16), (2, 3, 4))
    ws.append([])
    ws.append(["원본 파일", raw.path.name])
    ws.append(["담당자 파일", book.path.name])
    found = checks(raw, linked, book)
    _sheet(wb.create_sheet("확인필요"), ("구분", "내용", "줄 수", "금액"),
           found or [("확인할 것 없음", "", None, None)], (34, 90, 8, 14), (3, 4))
    data = wb.create_sheet(DATA_SHEET)
    heads = [c[0] for c in COLUMNS]
    _sheet(data, heads, ([get(k) for _, get, _ in COLUMNS] for k in linked), [c[2] for c in COLUMNS],
           [heads.index(h) + 1 for h in ("단가", "수량(원외)", "수량(원내)", "금액")])
    data.auto_filter.ref = data.dimensions
    wb.save(path)
    return path
