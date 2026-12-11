"""전체 통계 — rawdata 의 영업담당자(O열)를 담당자 기준으로 바꿔 통합 파일에 'yy.mm' 시트로 쌓고, 그 시트로 엑셀 피벗을 만든다.

  python -X utf8 total_stats.py <rawdata.xlsx> [--sheet 26.12] [--replace] [--no-desktop]

  - 담당자 규칙은 managers.py 에만 있다. 여기서는 그 결과(정산담당자)를 영업담당자 칸에 넣을 뿐이다.
    (윤병옥내과는 보험코드별 정산담당자 = 뉴트리에스/정원유니어스.)
  - 담당자를 못 찾은 줄은 영업담당자를 비워 두고(피벗에 '(비어 있음)' 으로 보인다) 결과에 목록으로 알린다.
  - 시트 이름 yy.mm 은 rawdata 의 가장 늦은 정산월. 같은 이름이 이미 있으면 replace 일 때만 덮어쓴다.
  - 피벗은 진짜 엑셀 피벗이라 xlwings(실제 Excel)로 만든다. 새 시트를 넣으면 피벗 원본을 그 시트로 옮긴다.
  - 통합 파일은 이 폴더의 '전체통계/' 에 누적하고, 끝나면 바탕화면에 사본을 둔다(같은 날은 덮어씀).
"""
import argparse
import datetime
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import managers
import reader
from reader import text

TOTAL_DIR = reader.HOME / "전체통계"
TOTAL_FILE = TOTAL_DIR / "전체통계_통합.xlsx"
BACKUP_NAME = "백업"                                   # 통합 파일 옆의 폴더
BACKUP_KEEP = 5
PIVOT_SHEET = "정산피벗"
PIVOT_NAME = "정산피벗표"
MANAGER_HEADER = "영업담당자"
PIVOT_ROWS = ("영업담당자", "거래처", "정산처", "제품")  # 제품 앞의 것들은 접어 둔다
PIVOT_COL = "정산월"
PIVOT_VALUE = "금액"
MONTHS = 4                                             # 월 시트·피벗에 넣는 최근 정산월 수
_SHEET = re.compile(r"^\d{2}\.\d{2}$")


class TotalStatsError(ValueError):
    """사용자에게 그대로 보여 줄 수 있는 오류."""


@dataclass(frozen=True)
class Missing:
    """담당자를 정하지 못한 항목 하나. kind 'client' = 거래처(기준 파일에 없거나 담당자 칸이 빔), 'item' = 품목별 담당자 시트에 없는 보험코드."""
    kind: str
    why: str
    hospital: str
    biz: str = ""                       # 사업자번호(10자리면 000-00-00000 모양)
    code: str = ""
    product: str = ""
    count: int = 0
    amount: float = 0.0


def biz_text(digits):
    return f"{digits[:3]}-{digits[3:5]}-{digits[5:]}" if len(digits) == 10 else digits


@dataclass
class Prepared:
    path: Path
    sheet_name: str
    header: list
    rows: list                                        # 값 목록(영업담당자 칸은 바꾼 값)
    unmatched: list = field(default_factory=list)     # Missing, 금액 큰 순
    problems: list = field(default_factory=list)      # reader 가 못 읽은 줄 (줄 번호, 이유)
    conflicts: list = field(default_factory=list)     # 기준 파일에서 같은 사업자번호에 담당자가 둘
    changed: int = 0                                  # 원본과 영업담당자 값이 달라진 줄 수


@dataclass
class Result:
    prepared: Prepared
    target: Path
    desktop_copy: "Path | None" = None
    replaced: bool = False
    pivot_created: bool = False


def sheet_name_for(lines):
    """가장 늦은 정산월 → 'yy.mm'. 정산월이 없으면 가장 늦은 처방월의 다음 달."""
    months = [x.input_month for x in lines if x.input_month]
    if months:
        y, m = map(int, max(months).split("-"))
    else:
        rx = [x.rx_month for x in lines]
        if not rx:
            raise TotalStatsError("읽은 처방 줄이 없어 시트 이름을 정할 수 없습니다.")
        y, m = map(int, max(rx).split("-"))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y % 100:02d}.{m:02d}"


def _raw_table(path):
    """원본의 (머리글 줄, 데이터 줄들 [(줄 번호, 값 목록)]). 열은 끝까지, 빈 줄은 건너뜀."""
    with reader.open_copy(path) as wb:
        ws, header_no, _ = reader._find_header(wb, {})
        width = 0
        all_rows = list(ws.iter_rows(min_row=header_no, values_only=True))
        header = list(all_rows[0])
        while header and header[-1] is None:
            header.pop()
        width = len(header)
        body = []
        for n, row in enumerate(all_rows[1:], header_no + 1):
            row = list(row[:width]) + [None] * (width - len(row))
            if any(text(v) for v in row):
                body.append((n, row))
        return header, body


def _missing(x, count, amount):
    ln = x.line
    if x.issue == managers.NO_ITEM:
        return Missing("item", x.issue, ln.hospital, biz_text(ln.biz), ln.code, ln.product, count, amount)
    return Missing("client", x.issue, ln.hospital, biz_text(ln.biz), count=count, amount=amount)


def _settle_month(x):
    """정산월. 없으면 처방월의 다음 달."""
    if x.input_month:
        return x.input_month
    y, m = map(int, x.rx_month.split("-"))
    return f"{y + 1}-01" if m == 12 else f"{y}-{m + 1:02d}"


def prepare(raw_path, book=None, sheet_name=None, months=MONTHS):
    """rawdata → 통합 시트에 넣을 내용(최근 정산월 months 개, None 이면 전부). 파일은 건드리지 않는다."""
    raw_path = Path(raw_path)
    book = book or managers.load()
    data = reader.read(raw_path)
    header, body = _raw_table(raw_path)
    keys = [reader._key(h) for h in header]
    if reader._key(MANAGER_HEADER) not in keys:
        raise TotalStatsError(f"'{MANAGER_HEADER}' 열을 찾지 못했습니다. (파일의 머리글: {', '.join(text(h) for h in header if h)})")
    col = keys.index(reader._key(MANAGER_HEADER))
    if months:
        keep = set(sorted({_settle_month(x) for x in data.lines})[-months:])
        old = {x.row for x in data.lines if _settle_month(x) not in keep}
        data.lines = [x for x in data.lines if x.row not in old]
        body = [(n, row) for n, row in body if n not in old]

    linked = {x.line.row: x for x in managers.link(data.lines, book)}
    rows, changed = [], 0
    bad = {}                                          # 묶음 열쇠 → [Missing 재료, 줄 수, 금액]
    for n, row in body:
        x = linked.get(n)
        if x is not None:
            new = x.settle_manager or None
            if text(row[col]) != text(new):
                changed += 1
            row[col] = new
            if x.issue:
                item = x.issue == managers.NO_ITEM        # 품목 사유는 거래처가 아니라 보험코드 단위로 묶는다
                key = ("item", x.line.code) if item else ("client", x.line.biz, x.issue)
                got = bad.setdefault(key, [x, 0, 0.0])
                got[1] += 1
                got[2] += x.line.amount
        rows.append(row)
    unmatched = sorted((_missing(v[0], v[1], v[2]) for v in bad.values()), key=lambda m: -m.amount)
    return Prepared(raw_path, sheet_name or sheet_name_for(data.lines), header, rows, unmatched,
                    list(data.problems), list(book.conflicts), changed)


# ── 통합 파일(Excel) ───────────────────────────────────────────────────

def _col_letter(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _check_writable(path):
    try:
        with open(path, "ab"):
            pass
    except PermissionError:
        raise TotalStatsError(f"'{Path(path).name}' 이(가) 열려 있습니다. 엑셀에서 닫고 다시 해 주세요.") from None


def _backup(target):
    if not target.exists():
        return
    folder = target.parent / BACKUP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(target, folder / f"{target.stem}_백업_({stamp}){target.suffix}")
    old = sorted(folder.glob(f"{target.stem}_백업_*{target.suffix}"), key=lambda p: p.name)
    for p in old[:-BACKUP_KEEP]:
        p.unlink()


def _text_columns(header, rows):
    """문자열만 있는 열 번호들 — 엑셀이 '2026-11' 같은 글자를 날짜로 바꾸지 못하게 서식을 글자로."""
    out = []
    for i in range(len(header)):
        vals = [r[i] for r in rows if r[i] is not None]
        if vals and all(isinstance(v, str) for v in vals):
            out.append(i)
    return out


def _sheet_names(wb):
    return [s.name for s in wb.sheets]


def _write_sheet(wb, prep, replace):
    names = _sheet_names(wb)
    replaced = prep.sheet_name in names
    if replaced and not replace:
        raise TotalStatsError(f"'{prep.sheet_name}' 시트가 이미 있습니다. 덮어쓰려면 확인해 주세요.")
    if replaced:
        ws = wb.sheets[prep.sheet_name]
        ws.cells.clear()
    else:
        later = [s for s in wb.sheets if _SHEET.match(s.name) and s.name > prep.sheet_name]   # 월 시트는 시간순
        if later:
            ws = wb.sheets.add(prep.sheet_name, before=later[0])
        elif PIVOT_SHEET in names:
            ws = wb.sheets.add(prep.sheet_name, before=wb.sheets[PIVOT_SHEET])
        else:
            ws = wb.sheets.add(prep.sheet_name, after=wb.sheets[-1])
    n, width = len(prep.rows), len(prep.header)
    for i in _text_columns(prep.header, prep.rows):
        ws.range((1, i + 1), (n + 1, i + 1)).number_format = "@"
    ws.range((1, 1)).value = [prep.header] + prep.rows
    ws.range((1, 1), (1, width)).api.Font.Bold = True
    ws.api.Activate()
    ws.api.Range("A2").Select()
    wb.app.api.ActiveWindow.FreezePanes = True
    ws.autofit("c")
    return ws, replaced, n, width


def _collapse(pt):
    for name in PIVOT_ROWS[:-1]:
        for item in pt.PivotFields(name).PivotItems():
            try:
                item.ShowDetail = False
            except Exception:
                pass


def _pivot(wb, src_ws, n, width):
    """피벗 원본을 새 시트로. 피벗 시트가 없으면 새로 만든다. 새로 만들었으면 True."""
    cache = wb.api.PivotCaches().Create(SourceType=1, SourceData=src_ws.range((1, 1), (n + 1, width)).api)
    names = _sheet_names(wb)
    created = PIVOT_SHEET not in names
    if created:
        ps = wb.sheets.add(PIVOT_SHEET, after=wb.sheets[-1])
        pt = cache.CreatePivotTable(TableDestination=ps.range("A3").api, TableName=PIVOT_NAME)
        col = pt.PivotFields(PIVOT_COL)
        col.Orientation, col.Position = 2, 1
        data = pt.AddDataField(pt.PivotFields(PIVOT_VALUE), "합계 : 금액", -4157)
        data.NumberFormat = "#,##0"
    else:
        ps = wb.sheets[PIVOT_SHEET]
        pt = ps.api.PivotTables(1)
        pt.ChangePivotCache(cache)
    for i, f in enumerate(PIVOT_ROWS, 1):                 # 이미 있는 피벗도 행 구성을 맞춘다
        fld = pt.PivotFields(f)
        fld.Orientation, fld.Position = 1, i
    pt.RefreshTable()
    pt.PivotFields(PIVOT_COL).AutoSort(1, PIVOT_COL)      # 월은 왼쪽이 과거, 오른쪽이 최신
    pt.SaveData = True      # 원본 데이터를 파일에 함께 저장해야 열자마자 펼치기가 된다(끄면 '원본 데이터 없이 저장되었습니다' 경고)
    _collapse(pt)
    ps.activate()
    return created


def sheet_exists(prep, target=None):
    target = Path(target or TOTAL_FILE)
    return target.exists() and prep.sheet_name in _existing_sheets(target)


def add_month(raw_path, replace=False, sheet_name=None, desktop=True, book=None, target=None, prep=None):
    """rawdata 한 달치를 통합 파일에 시트로 추가하고 피벗을 갱신한다. prep 은 미리 만들어 둔 prepare() 결과."""
    import xlwings as xw
    try:
        import pythoncom
        pythoncom.CoInitialize()                      # 화면 쪽 작업 스레드에서도 엑셀을 부를 수 있게
    except ImportError:
        pass

    prep = prep or prepare(raw_path, book=book, sheet_name=sheet_name)
    target = Path(target or TOTAL_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        _check_writable(target)
        if prep.sheet_name in _existing_sheets(target) and not replace:
            raise TotalStatsError(f"'{prep.sheet_name}' 시트가 이미 있습니다. 덮어쓰려면 확인해 주세요.")
    _backup(target)

    app = xw.App(visible=False, add_book=False)
    try:
        app.display_alerts = False
        app.screen_updating = False
        wb = app.books.open(str(target)) if target.exists() else app.books.add()
        fresh = not target.exists()
        ws, replaced, n, width = _write_sheet(wb, prep, replace)
        created = _pivot(wb, ws, n, width)
        if fresh:
            for s in list(wb.sheets):
                if s.name not in (prep.sheet_name, PIVOT_SHEET):
                    s.delete()
            wb.save(str(target))
        else:
            wb.save()
        wb.close()
    finally:
        app.quit()
    result = Result(prep, target, replaced=replaced, pivot_created=created)
    if desktop:
        result.desktop_copy = copy_to_desktop(target)
    return result


def _existing_sheets(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    try:
        return wb.sheetnames
    finally:
        wb.close()


def copy_to_desktop(target=None):
    target = target or TOTAL_FILE
    desk = Path.home() / "Desktop"
    out = desk / f"{Path(target).stem}_({datetime.date.today():%y%m%d}){Path(target).suffix}"
    shutil.copy2(target, out)
    return out


def report(res):
    p = res.prepared
    lines = [f"시트 '{p.sheet_name}' {'덮어씀' if res.replaced else '추가'}: {len(p.rows):,}줄, "
             f"영업담당자 {p.changed:,}줄 바뀜",
             f"통합 파일: {res.target}"]
    if res.desktop_copy:
        lines.append(f"바탕화면 사본: {res.desktop_copy}")
    if p.unmatched:
        lines.append(f"\n※ 담당자를 못 찾아 비워 둔 거래처 {len(p.unmatched)}곳 — 담당자 기준 파일 확인 필요")
        lines += [f"  {m.hospital} ({m.biz or '사업자번호 없음'}){' ' + m.code + ' ' + m.product if m.kind == 'item' else ''} "
                  f"{m.why}: {m.count}줄, {m.amount:,.0f}원" for m in p.unmatched]
    if p.conflicts:
        lines.append(f"\n※ 기준 파일에 같은 사업자번호의 담당자가 둘인 곳 {len(p.conflicts)}곳 (위쪽 줄 사용)")
        lines += [f"  {n} ({b}): {a} / {c}" for b, n, a, c in p.conflicts]
    if p.problems:
        lines.append(f"\n※ 읽지 못해 영업담당자를 바꾸지 않은 줄 {len(p.problems)}줄")
        lines += [f"  {n}줄: {why}" for n, why in p.problems[:20]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("raw")
    ap.add_argument("--sheet", help="시트 이름(기본: 가장 늦은 정산월의 yy.mm)")
    ap.add_argument("--replace", action="store_true", help="같은 이름의 시트를 덮어쓴다")
    ap.add_argument("--no-desktop", action="store_true")
    ap.add_argument("--target", help="통합 파일(기본: 전체통계/전체통계_통합.xlsx)")
    a = ap.parse_args(argv)
    try:
        res = add_month(a.raw, replace=a.replace, sheet_name=a.sheet, desktop=not a.no_desktop,
                        target=a.target)
    except (TotalStatsError, reader.MissingColumns) as e:
        print(e)
        return 1
    print(report(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
