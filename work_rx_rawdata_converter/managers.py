"""담당자 연결 — 담당자 기준 파일(담당자_기준.xlsx)을 읽고 처방 줄마다 담당자를 정한다. 담당자 규칙은 이 모듈에만 둔다.

  - 담당자는 기준 파일이 정한다. 마감 파일의 담당자 시트와 원본 파일의 담당자 칸은 읽지 않는다.
  - 처방 내용(처방월·품목·수량·금액)은 새로 받은 rawdata 가 우선한다.
  - '거래처별 담당자' 시트: 거래처는 사업자번호(숫자만)로 연결한다. 시트의 표 전체를 읽는다.
  - 이름이 '… 품목' 인 시트: 담당자 자리에 '품목담당 거래처' 이름이 적힌 거래처는 품목별 담당자다:
      담당자 = 그 거래처 이름 (평소 보기), 정산담당자 = 보험코드의 담당자 (정산 확인 보기).
    같은 코드가 두 줄이면 위쪽 줄을 쓴다.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import reader
from reader import biz_number, insurance_code, text
from shared import names

MASTER = Path(__file__).resolve().with_name("담당자_기준.xlsx")
SHEET = "거래처별 담당자"
ITEM_SUFFIX = " 품목"                    # 품목별 담당자 시트 이름의 끝
CLIENT_COLUMNS = ("사업자번호", "거래처명", "담당자")
ITEM_COLUMNS = ("품목담당 거래처", "보험코드", "제품", "담당자")
_HEADER_SCAN = 10

NO_CLIENT = "담당자 기준 파일에 없는 거래처"
NO_MANAGER = "담당자 칸이 빈 거래처"
NO_ITEM = "품목별 담당자 시트에 없는 보험코드"


@dataclass
class ManagerBook:
    path: Path
    clients: dict = field(default_factory=dict)       # 사업자번호 → (거래처명, 담당자)
    split_title: str = ""                             # 품목별 담당자를 쓰는 거래처 표시
    by_code: dict = field(default_factory=dict)       # 보험코드 → 담당자
    conflicts: list = field(default_factory=list)     # 같은 사업자번호에 담당자가 둘

    def is_split(self, manager):
        return bool(self.split_title) and names.hospital_key(manager) == names.hospital_key(self.split_title)


@dataclass(frozen=True)
class Linked:
    line: "reader.Line"
    manager: str                        # 평소 보기
    settle_manager: str                 # 정산 확인 보기
    issue: str = ""


def _table(wb, sheet, columns, path):
    """시트에서 머리글을 찾아 아래 줄들을 {머리글: 값} 으로 돌려준다."""
    if sheet not in wb.sheetnames:
        raise ValueError(f"'{sheet}' 시트가 없습니다: {path.name}")
    ws = wb[sheet]
    ws.reset_dimensions()
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    for n, row in enumerate(rows[:_HEADER_SCAN]):
        keys = [re.sub(r"\s+", "", text(v)) for v in row]
        at = {c: keys.index(k) for c in columns if (k := re.sub(r"\s+", "", c)) in keys}
        if len(at) == len(columns):
            return [{c: r[i] if i < len(r) else None for c, i in at.items()} for r in rows[n + 1:]]
    raise ValueError(f"'{sheet}' 시트에서 '{'·'.join(columns)}' 머리글을 찾지 못했습니다.")


def load(path=MASTER):
    path = Path(path)
    with reader.open_copy(path) as wb:
        clients = _table(wb, SHEET, CLIENT_COLUMNS, path)
        item_sheet = next((s for s in wb.sheetnames if s.endswith(ITEM_SUFFIX)), None)
        if item_sheet is None:
            raise ValueError(f"이름이 '{ITEM_SUFFIX.strip()}' 으로 끝나는 시트가 없습니다: {path.name}")
        items = _table(wb, item_sheet, ITEM_COLUMNS, path)
    book = ManagerBook(path)

    for row in items:
        title, code, manager = text(row["품목담당 거래처"]), insurance_code(row["보험코드"]), text(row["담당자"])
        book.split_title = book.split_title or title
        if code and manager:
            book.by_code.setdefault(code, manager)      # 위쪽 줄 우선

    for row in clients:
        biz = biz_number(row["사업자번호"])
        if not biz:
            continue
        name, manager = text(row["거래처명"]), text(row["담당자"])
        old = book.clients.get(biz)
        if old is None or not old[1]:
            book.clients[biz] = (name, manager)
        elif manager and manager != old[1]:
            book.conflicts.append((biz, name, old[1], manager))   # 위쪽 줄 우선, 확인 필요로 알린다
    return book


def link_one(line, book):
    client = book.clients.get(line.biz)
    if client is None:
        return Linked(line, "", "", NO_CLIENT)
    manager = client[1]
    if not manager:
        return Linked(line, "", "", NO_MANAGER)
    if not book.is_split(manager):
        return Linked(line, manager, manager)
    settle = book.by_code.get(line.code, "")
    return Linked(line, book.split_title, settle, "" if settle else NO_ITEM)


def link(lines, book):
    return [link_one(x, book) for x in lines]


def renamed(lines, book):
    """사업자번호는 같은데 이름이 다른 곳 (시트 이름, 원본 이름) — 연결은 되며 알려 주기만 한다."""
    out = set()
    for x in lines:
        client = book.clients.get(x.biz)
        if client and names.hospital_key(client[0]) != names.hospital_key(x.hospital):
            out.add((client[0], x.hospital))
    return sorted(out)


# ── 기준 파일에 담당자 덧붙이기 ─────────────────────────────────────────

BACKUP_KEEP = 5


def known_managers(book):
    """화면에서 고를 수 있는 담당자 이름들(기준 파일에 이미 있는 것). 품목별 담당자 거래처 표시는 뺀다."""
    names_ = {m for _, m in book.clients.values() if m} | set(book.by_code.values())
    return sorted(n for n in names_ if n and not book.is_split(n))


def _locate(ws, columns):
    """(머리글 줄 번호 1부터, {열 이름: 열 번호 1부터}). 못 찾으면 ValueError."""
    for n, row in enumerate(ws.iter_rows(max_row=_HEADER_SCAN, values_only=True), 1):
        keys = [re.sub(r"\s+", "", text(v)) for v in row]
        at = {c: keys.index(k) + 1 for c in columns if (k := re.sub(r"\s+", "", c)) in keys}
        if len(at) == len(columns):
            return n, at
    raise ValueError(f"'{ws.title}' 시트에서 '{'·'.join(columns)}' 머리글을 찾지 못했습니다.")


def _next_row(ws, header_no, first_col):
    """표의 첫 빈 줄 — 정산파일변경이 첫 빈 줄에서 읽기를 멈추므로 빈 줄을 건너뛰어 쓰지 않는다."""
    n = header_no + 1
    while text(ws.cell(n, first_col).value):
        n += 1
    return n


def _backup_master(path):
    import datetime
    import shutil
    stamp = datetime.datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(path, path.with_name(f"{path.stem}_백업_({stamp}){path.suffix}"))
    olds = sorted(path.parent.glob(f"{path.stem}_백업_(*_*){path.suffix}"), key=lambda p: p.name)
    for old in olds[:-BACKUP_KEEP]:
        old.unlink()


def add_assignments(entries, path=None):
    """담당자를 기준 파일에 적는다. 저장한 개수를 돌려주고, 담당자 칸이 빈 항목은 건너뛴다.

      {"kind": "client",  "biz": "123-45-67890", "name": 거래처명, "manager": 담당자}  → '거래처별 담당자' (사업자번호가 이미 있으면 그 줄의 담당자 칸)
      {"kind": "item", "code": 보험코드, "product": 제품, "manager": 담당자}          → 품목별 담당자 시트
    저장 전에 파일을 복사해 둔다(최근 5개). 엑셀에서 열려 있으면 PermissionError.
    """
    import openpyxl
    path = Path(path or MASTER)
    todo = [e for e in entries if text(e.get("manager"))]
    if not todo:
        return dict(clients=0, items=0)
    try:
        with open(path, "ab"):
            pass
    except PermissionError:
        raise PermissionError(f"'{path.name}' 이(가) 열려 있습니다. 엑셀에서 닫고 다시 해 주세요.") from None
    wb = openpyxl.load_workbook(path)
    try:
        done = dict(clients=0, items=0)
        for e in todo:
            manager = text(e["manager"])
            if e.get("kind") == "item":
                item_sheet = next((n for n in wb.sheetnames if n.endswith(ITEM_SUFFIX)), None)
                if item_sheet is None:
                    raise ValueError(f"이름이 '{ITEM_SUFFIX.strip()}' 으로 끝나는 시트가 없습니다: {path.name}")
                ws = wb[item_sheet]
                head, at = _locate(ws, ITEM_COLUMNS)
                code = insurance_code(e["code"])
                if any(insurance_code(ws.cell(r, at["보험코드"]).value) == code
                       for r in range(head + 1, ws.max_row + 1) if text(ws.cell(r, at["보험코드"]).value)):
                    continue                                # 이미 있는 코드(위쪽 줄 우선)는 건드리지 않는다
                title = text(ws.cell(head + 1, at["품목담당 거래처"]).value)
                row = _next_row(ws, head, at["품목담당 거래처"])
                for col, val in (("품목담당 거래처", title), ("보험코드", code), ("제품", text(e.get("product"))), ("담당자", manager)):
                    cell = ws.cell(row, at[col], val)
                    cell.number_format = "@"
                done["items"] += 1
            else:
                ws = wb[SHEET]
                head, at = _locate(ws, CLIENT_COLUMNS)
                biz = biz_number(e["biz"])
                if not biz:
                    continue
                hit = next((r for r in range(head + 1, ws.max_row + 1)
                            if biz_number(ws.cell(r, at["사업자번호"]).value) == biz), None)
                if hit is not None:
                    if text(ws.cell(hit, at["담당자"]).value):
                        continue                            # 이미 담당자가 있는 줄은 덮어쓰지 않는다
                    ws.cell(hit, at["담당자"], manager).number_format = "@"
                else:
                    row = _next_row(ws, head, at["사업자번호"])
                    for col, val in (("사업자번호", text(e["biz"])), ("거래처명", text(e.get("name"))), ("담당자", manager)):
                        ws.cell(row, at[col], val).number_format = "@"
                done["clients"] += 1
        if done["clients"] or done["items"]:
            _backup_master(path)
            wb.save(path)
        return done
    finally:
        wb.close()
