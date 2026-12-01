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
