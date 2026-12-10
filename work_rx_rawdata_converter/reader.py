"""받은 처방 rawdata 읽기 — 원본 양식 해석은 이 모듈에만 둔다.

  - 열은 위치가 아니라 머리글 이름으로 찾는다(양식이 매번 조금씩 바뀐다).
  - 필수 항목을 못 찾으면 추측하지 않고 MissingColumns 를 낸다. 사용자가 고른 이름은 mapping 으로 받는다.
  - 원본은 임시 복사본을 읽기 전용으로 연다. 사용자 파일은 건드리지 않는다.
  - 읽지 못한 줄은 버리지 않고 problems 에 남긴다.
"""
import contextlib
import datetime
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

REQUIRED = ("처방월", "거래처", "사업자등록번호", "정산처", "보험코드", "제품", "금액")
OPTIONAL = ("정산월", "단가", "수량(원외)", "수량(원내)", "처방전상태", "제조사", "처방전 비고")
NORMAL_STATUS = "등록"
_HEADER_SCAN = 10                       # 머리글은 위에서 이 줄 안에 있다고 본다
_MONTH = re.compile(r"^(\d{4})\s*(?:[-./년])?\s*(\d{1,2})\s*(?:월|[-./]\s*\d{1,2}.*)?$")


class MissingColumns(ValueError):
    def __init__(self, missing, headers, ambiguous=()):
        self.missing, self.headers, self.ambiguous = list(missing), list(headers), list(ambiguous)
        msg = []
        if self.missing:
            msg.append("필수 항목을 찾지 못했습니다: " + ", ".join(self.missing))
        if self.ambiguous:
            msg.append("같은 머리글이 두 번 있어 고를 수 없습니다: " + ", ".join(self.ambiguous))
        super().__init__(" / ".join(msg) + f"\n파일의 머리글: {', '.join(h for h in self.headers if h)}")


@dataclass(frozen=True)
class Line:
    row: int                            # 원본 엑셀의 줄 번호
    rx_month: str                       # 처방월 'YYYY-MM'
    input_month: str                    # 정산월(입력월), 없으면 ''
    hospital: str
    biz: str                            # 사업자번호(숫자만)
    pharma: str                         # 정산처
    code: str                           # 보험코드
    product: str
    amount: float
    price: "float | None" = None
    qty_out: "float | None" = None
    qty_in: "float | None" = None
    status: str = ""
    maker: str = ""                     # 제조사
    note: str = ""                      # 처방전 비고


@dataclass
class RawData:
    path: Path
    sheet: str
    lines: list = field(default_factory=list)
    problems: list = field(default_factory=list)      # (줄 번호, 이유)


# ── 값 정리 ────────────────────────────────────────────────────────────

def text(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return "" if v is None else str(v).strip()


def biz_number(v):
    return re.sub(r"\D", "", text(v))


def insurance_code(v):
    """숫자 코드는 9자리로(엑셀에서 앞의 0이 떨어진다), 'SB0360937' 같은 코드는 대문자로."""
    t = text(v)
    return t.zfill(9) if t.isdigit() else t.upper()


def month_text(v):
    """'2026-10'·'202610'·'2026년 10월'·날짜 → '2026-10'. 읽을 수 없으면 ''."""
    if isinstance(v, datetime.date):
        return f"{v.year:04d}-{v.month:02d}"
    m = _MONTH.match(text(v))
    if not m or not 1 <= int(m.group(2)) <= 12:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}"


def number(v):
    """금액·수량. 빈칸이거나 숫자가 아니면 None."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return float(text(v).replace(",", ""))
    except ValueError:
        return None


# ── 파일 ───────────────────────────────────────────────────────────────

@contextlib.contextmanager
def open_copy(path):
    """임시 복사본을 읽기 전용(값만)으로 연다."""
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix="rxraw_") as tmp:
        copy = Path(tmp) / ("copy" + path.suffix)
        shutil.copy2(path, copy)
        wb = openpyxl.load_workbook(copy, read_only=True, data_only=True)
        try:
            yield wb
        finally:
            wb.close()


def _key(header):
    return re.sub(r"\s+", "", text(header))


def _columns(header_row, mapping):
    """{항목: 열 번호}, 못 찾은 필수 항목, 두 번 나온 항목."""
    keys = [_key(h) for h in header_row]
    found, missing, ambiguous = {}, [], []
    for name in REQUIRED + OPTIONAL:
        want = _key(mapping.get(name, name))
        at = [i for i, k in enumerate(keys) if k == want]
        if len(at) == 1:
            found[name] = at[0]
        elif name in REQUIRED:
            (ambiguous if at else missing).append(name)
    return found, missing, ambiguous


def _find_header(wb, mapping):
    """필수 항목이 모두 있는 (시트, 머리글 줄 번호, 열). 없으면 가장 많이 맞은 줄을 기준으로 MissingColumns."""
    best = None
    for ws in wb.worksheets:
        ws.reset_dimensions()           # 내려받은 파일은 크기 정보가 틀린 경우가 있다
        for n, row in enumerate(ws.iter_rows(max_row=_HEADER_SCAN, values_only=True), 1):
            cols, missing, ambiguous = _columns(row, mapping)
            if not missing and not ambiguous:
                return ws, n, cols
            score = sum(name in cols for name in REQUIRED)
            if best is None or score > best[0]:
                best = (score, missing, [text(h) for h in row], ambiguous)
    if best is None:
        raise MissingColumns(REQUIRED, [])
    raise MissingColumns(*best[1:])


RAW_PATTERN = "처방데이터_엑셀_*.xlsx"      # 내려받은 rawdata 이름. 뒤의 숫자는 받은 시각(yyyymmddhhmmss)


def _home():
    """담당자 기준 파일·rawdata·통합 파일을 두는 폴더.
    exe(work_settlement_checker/dist/*.exe)에서는 __file__ 이 닫으면 지워지는 임시 폴더라 exe 위치에서 찾는다."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parents[2] / "work_rx_rawdata_converter"
    return Path(__file__).resolve().parent


HOME = _home()
RAW_DIR = HOME                              # rawdata 를 모아 두는 곳(담당자 기준 파일과 같은 폴더)


def raw_files(folder=None):
    """폴더의 rawdata, 받은 시각(이름) 순."""
    return sorted(Path(folder or RAW_DIR).glob(RAW_PATTERN), key=lambda p: p.name)


def merge_lines(files):
    """받은 시각 순의 [파일별 줄 목록] → 합친 줄. 같은 병원·처방월은 나중에 받은 파일 것만 쓴다.
    그래서 이번 달치만 받아도 앞선 달은 먼저 받은 파일에서 남는다."""
    taken = {}
    for lines in files:
        part = {}
        for x in lines:
            part.setdefault((x.biz, x.rx_month), []).append(x)
        taken.update(part)
    return [x for group in taken.values() for x in group]


def read(path, mapping=None):
    """원본 파일 → RawData. mapping = {항목: 이 파일에서의 머리글 이름}."""
    with open_copy(path) as wb:
        ws, header_no, cols = _find_header(wb, mapping or {})
        data = RawData(Path(path), ws.title)
        rows = ws.iter_rows(min_row=header_no + 1, values_only=True)
        for n, row in enumerate(rows, header_no + 1):
            if not any(text(v) for v in row):
                continue
            get = lambda name: row[cols[name]] if name in cols and cols[name] < len(row) else None
            month, hospital, amount = month_text(get("처방월")), text(get("거래처")), number(get("금액"))
            bad = [label for label, ok in (("처방월", month), ("거래처", hospital), ("금액", amount is not None)) if not ok]
            if bad:
                data.problems.append((n, f"{'·'.join(bad)}을(를) 읽을 수 없음: "
                                         f"{text(get('처방월'))} / {hospital} / {text(get('금액'))}"))
                continue
            data.lines.append(Line(
                row=n, rx_month=month, input_month=month_text(get("정산월")), hospital=hospital,
                biz=biz_number(get("사업자등록번호")), pharma=text(get("정산처")),
                code=insurance_code(get("보험코드")), product=text(get("제품")), amount=amount,
                price=number(get("단가")), qty_out=number(get("수량(원외)")), qty_in=number(get("수량(원내)")),
                status=text(get("처방전상태")), maker=text(get("제조사")), note=text(get("처방전 비고"))))
    return data
