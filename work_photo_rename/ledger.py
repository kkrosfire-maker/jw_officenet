"""통계 장부 모듈 — '통계입력확인' 엑셀(기본파일 / 이번 달 작업 엑셀)에 대한 모든 규칙을 한곳에 모았다.

  - 시트 구조(열 위치)와 "같은 줄" 판정 기준          → Schema, row_key
  - 읽기(병원·제약사 이력, 특이사항 이월)              → MasterExcel
  - 쓰기(입력완료 표시·줄 삽입·메모·작업본 생성·통계완료 병합) → mark_done, set_notes, create_work_file, merge_into_base
  - 정산 알림(work_settlement_checker)도 이 모듈을 쓴다 → Row, read_month_rows, set_status
  - 화면을 멈추지 않는 백그라운드 반영과 중복 방지      → Ledger  (화면 코드는 이것만 부르면 된다)

시트 열: 연도 | 담당자명 | 상태(헤더 없음) | 거래처명 | 처방월 | 입력월(=정산월) | 제약사명 | 통합(수식) | ... | 특이사항
열 위치는 헤더 이름으로 찾고, 못 찾으면 위 순서의 기본 위치를 쓴다.
"""
import copy
import datetime
import queue
import re
import shutil
import tempfile
import threading
from collections import Counter, defaultdict, namedtuple
from dataclasses import dataclass
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

import rxmonth
from names import NameBook, clean_pharma, hospital_key, memo_key, norm   # noqa: F401  (memo_key는 호출자 편의로 다시 내보냄)

SHEET = "통계입력확인"
# ── 상태 열의 값과 그 뜻 (사진 프로그램·정산 알림 공통. 상태에 관한 규칙은 여기에만 둔다) ──
DONE = "입력완료"
NOSTATS = "통계없음"               # 이번 달 통계 자료가 없는 줄
NOSETTLE = "정산불가"
CARRIED = "통계이월"               # 이번 달에 내지 않고 다음 달로 넘긴 줄
FINISHED = (DONE, NOSTATS, NOSETTLE, CARRIED)   # 이번 달 처리가 끝난 줄: 알림에서 완료, 통계완료 때 기본파일에 반영
PROVISIONAL = (NOSTATS, CARRIED)                # 뒤에 자료가 들어오면 바뀔 수 있는 상태: 사진 저장이 덮어쓰고, 병합 때 갱신


def _save_safely(wb, path):
    """엑셀을 임시 파일에 먼저 저장한 뒤 원본과 바꿔치기한다.
    openpyxl의 wb.save는 원본을 먼저 비우고 그 자리에 쓰기 때문에, 저장 도중 실패하면 원본이 빈 파일로 남는다(실제로 발생)."""
    path = Path(path)
    tmp = path.with_name(f"{path.stem}.저장중.tmp{path.suffix}")   # openpyxl이 확장자(.xlsx)를 요구한다
    try:
        wb.save(tmp)
        if not tmp.stat().st_size > 1000:
            raise OSError("저장된 임시 파일이 비정상입니다")
        openpyxl.load_workbook(tmp, read_only=True).close()      # 열리는 파일인지 확인한 뒤에만 교체
        tmp.replace(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


# ── 시트 구조 ────────────────────────────────────────────────────────────

class Schema:
    """열 번호(1부터). 헤더 이름으로 찾고, 없으면 기본 위치."""
    DEFAULTS = dict(year=1, manager=2, status=3, hospital=4, rx_month=5, input_month=6,
                    pharma=7, combined=8, mark=9, note=10)   # mark = I열(헤더 없음): 입력완료·정산불가 저장 시 1
    HEADERS = {"연도": "year", "담당자명": "manager", "거래처명": "hospital", "처방월": "rx_month",
               "입력월": "input_month", "제약사명": "pharma", "통합": "combined", "특이사항": "note"}

    def __init__(self, header=()):
        for k, v in self.DEFAULTS.items():
            setattr(self, k, v)
        for i, name in enumerate(header, start=1):
            key = self.HEADERS.get(str(name).strip()) if name is not None else None
            if key:
                setattr(self, key, i)

    @classmethod
    def of(cls, ws):
        return cls([c.value for c in ws[1]])

    def combined_formula(self, r):
        h, m, p = (get_column_letter(c) for c in (self.hospital, self.rx_month, self.pharma))
        return f'=CONCATENATE({h}{r}," ",{m}{r}," ",{p}{r})'

    @property
    def copy_cols(self):
        """새 줄에 값을 옮길 열들 (통합 수식은 줄마다 새로 만든다)."""
        return [self.year, self.manager, self.status, self.hospital, self.rx_month,
                self.input_month, self.pharma, self.mark, self.note]


def _sheet(wb):
    return wb[SHEET] if SHEET in wb.sheetnames else wb.active


def _text(ws, r, c):
    return str(ws.cell(r, c).value or "").strip()


def row_key(ws, sc, r):
    """'같은 건' 판정 기준: (연도, 병원, 처방월, 제약사 정규화 이름)."""
    rx = _text(ws, r, sc.rx_month)
    return (ws.cell(r, sc.year).value, hospital_key(_text(ws, r, sc.hospital)), rxmonth.parse(rx) or rx,      # '8월'='08월'
            norm(clean_pharma(_text(ws, r, sc.pharma))))


def pair_matches(ws, sc, r, hospital, pharma):
    """병원·제약사만 같은 줄인가 (월 무관 — 메모처럼 월을 넘어 이어지는 정보용)."""
    return hospital_key(_text(ws, r, sc.hospital)) == hospital_key(hospital) and norm(clean_pharma(_text(ws, r, sc.pharma))) == norm(pharma)


def insert_row_after(ws, sc, after_row):
    """after_row 바로 아래에 빈 줄을 끼워 넣고 그 줄 번호를 돌려준다.
    openpyxl의 insert_rows는 수식을 고쳐 주지 않아서 통합 수식을 줄 번호에 맞게 다시 쓰고, 필터 범위를 늘린다.
    서식은 위 줄에서 복사한다."""
    n = after_row + 1
    ws.insert_rows(n)
    for c in range(1, ws.max_column + 1):
        s = ws.cell(after_row, c)
        if s.has_style:
            ws.cell(n, c)._style = copy.copy(s._style)
    ws.cell(n, sc.combined).value = "=CONCATENATE"       # 아래 루프에서 줄 번호에 맞게 채워짐
    for r in range(n, ws.max_row + 1):
        v = ws.cell(r, sc.combined).value
        if isinstance(v, str) and v.startswith("=CONCATENATE"):
            ws.cell(r, sc.combined).value = sc.combined_formula(r)
    if ws.auto_filter.ref:
        ws.auto_filter.ref = re.sub(r"(\d+)$", str(ws.max_row), ws.auto_filter.ref)
    return n


# ── 읽기: 이력 ───────────────────────────────────────────────────────────

class MasterExcel:
    """엑셀을 읽기 전용으로 읽어 병원·제약사 이력을 제공한다. self.rows 는 엑셀 순서(아래쪽이 최근)."""

    hidden = frozenset()      # 병원별로 목록에서 지운 제약사의 memo_key 들 (엑셀 기록은 그대로, 후보·특이사항에서만 뺀다)

    def _is_hidden(self, hospital, pharma):
        return memo_key(hospital, pharma) in self.hidden

    def __init__(self, path: str):
        self.path = path
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = _sheet(wb)
        rows = ws.iter_rows(values_only=True)
        header = [(str(c).strip() if c is not None else "") for c in next(rows)]
        sc = Schema(header)
        i = {k: getattr(sc, k) - 1 for k in Schema.DEFAULTS}
        self.rows = []
        for r in rows:
            if len(r) <= max(i["hospital"], i["pharma"]) or not r[i["hospital"]] or not r[i["pharma"]]:
                continue

            def cell(k):
                return r[i[k]] if len(r) > i[k] else None
            self.rows.append({
                "year": cell("year"), "manager": cell("manager"), "status": cell("status"),
                "hospital": str(cell("hospital")).strip(), "rx_month": str(cell("rx_month") or "").strip(),
                "pharma": clean_pharma(str(cell("pharma"))),
                "input_month": str(cell("input_month") or "").strip(),
                "note": str(cell("note")).strip() if cell("note") else "",
            })
        wb.close()
        self._index()

    _hospital_key = staticmethod(hospital_key)

    def _merge_hospital_aliases(self):
        """같은 병원의 다른 표기('X' / 'X의원')를 하나로 통일한다 (원본 dict는 건드리지 않음).
        표기는 가장 최근 처방월 줄의 것, 같은 달에 둘 다 있으면 더 긴 쪽('X의원')."""
        best = {}          # 병원키 -> ((기간, 이름 길이, 줄번호), 표기)
        for j, r in enumerate(self.rows):
            k = self._hospital_key(r["hospital"])
            rank = (self._period(r) or (0, 0), len(r["hospital"]), j)
            if k not in best or rank >= best[k][0]:
                best[k] = (rank, r["hospital"])
        self.rows = [r if r["hospital"] == best[self._hospital_key(r["hospital"])][1]
                     else dict(r, hospital=best[self._hospital_key(r["hospital"])][1]) for r in self.rows]

    def _index(self):
        self._merge_hospital_aliases()
        order = sorted(range(len(self.rows)),
                       key=lambda j: (self.rows[j]["year"] if isinstance(self.rows[j]["year"], int) else 0, j))
        self.names = NameBook.from_names(self.rows[j]["pharma"] for j in order)   # 이름별 가장 최근 표기

    def merged_with(self, other):
        """기본파일 이력에 이번 달 작업본의 줄을 더한 새 객체 (새로 생긴 병원·제약사가 후보에 들어온다)."""
        m = copy.copy(self)
        m.rows = list(self.rows) + list(other.rows)
        m._index()
        return m

    def hospitals(self):
        return list(dict.fromkeys(r["hospital"] for r in self.rows))

    def all_pharmas(self):
        return sorted(set(r["pharma"] for r in self.rows))

    def manager_of(self, hospital):
        return next((r["manager"] for r in self.rows if r["hospital"] == hospital and r["manager"]), None)

    RECENT_MONTHS = 4      # 후보로 치는 기간: 엑셀에서 가장 최근 처방월부터 거슬러 4개월 (옛 자료의 끊긴 제약사 제외)

    @staticmethod
    def _period(r):
        """그 줄의 처방 (연도, 월) — 규칙은 rxmonth.period_of."""
        return rxmonth.period_of(r["year"], r["rx_month"], r["input_month"])

    def recent_periods(self):
        """가장 최근 처방월부터 RECENT_MONTHS개월의 (연도, 월) 집합."""
        latest = max((p for p in map(self._period, self.rows) if p), default=None)
        return rxmonth.recent_periods(latest, self.RECENT_MONTHS)

    def hospital_pharmas(self, hospital: str, month: str = None):
        """그 병원에서 최근 4개월 안에 처방이 나온 제약사. 고른 처방월(그 처방 연도) 항목은 4개월이 지났어도 맨 앞에, 나머지는 빈도순.
        (작년 같은 달 기록은 고른 월로 치지 않는다)"""
        recent = self.recent_periods()
        m = rxmonth.parse(month)
        chosen = (rxmonth.year_for(m), m) if m else None
        cnt = Counter(r["pharma"] for r in self.rows
                      if r["hospital"] == hospital and self._period(r) in recent
                      and not self._is_hidden(hospital, r["pharma"]))
        cur = list(dict.fromkeys(r["pharma"] for r in self.rows
                                 if r["hospital"] == hospital and chosen and self._period(r) == chosen
                                 and not self._is_hidden(hospital, r["pharma"])))
        return cur + [p for p, _ in cnt.most_common() if p not in cur]

    def pharmas_for(self, hospital: str, month: str, year=None):
        """해당 병원·처방월에 엑셀에 올라 있는 제약사 (엑셀 순서 유지)."""
        return list(dict.fromkeys(
            r["pharma"] for r in self.rows
            if r["hospital"] == hospital and rxmonth.same(r["rx_month"], month)
            and (year is None or r["year"] == year or (self._period(r) or (None,))[0] == year)
            and not self._is_hidden(hospital, r["pharma"])))

    def notes_for(self, hospital, memos=None, month=None):
        """그 병원의 제약사별 특이사항 [{pharma, note, tag}] 을 가나다순으로.
        note = 프로그램에서 고친 메모(memos) > 엑셀 특이사항 열의 가장 최근 값(이전 달 것은 tag로 출처 표시)."""
        memos = memos or {}
        groups = {}
        for r in self.rows:
            if r["hospital"] != hospital or self._is_hidden(hospital, r["pharma"]):
                continue
            g = groups.setdefault(norm(r["pharma"]), {"pharma": r["pharma"], "note": "", "tag": ""})
            g["pharma"] = r["pharma"]
            if r["note"]:
                g["note"] = r["note"]
                g["tag"] = "" if (month and rxmonth.same(r["rx_month"], month)) else f"{r['rx_month']} 기록"
        out = []
        for g in groups.values():
            key = memo_key(hospital, g["pharma"])
            if key in memos:
                g["note"], g["tag"] = memos[key], ""
            out.append(g)
        out.sort(key=lambda g: norm(g["pharma"]))
        return out

    def match_pharma(self, raw, hospital=None, prefer=None, threshold=0.6):
        """사진에서 읽은 글자와 가장 비슷한 제약사 (이름, 유사도). 그 병원 제약사는 점수를 조금 더 쳐준다."""
        favored = set()
        if hospital and hospital in set(self.hospitals()):
            favored = {norm(p) for p in self.hospital_pharmas(hospital)}
        return self.names.closest(raw, prefer, favored, threshold)

    def guess_from_filename(self, path):
        """사진 파일명에서 병원명(과 제약사명)을 추측한다. 못 찾으면 (None, None)."""
        stem = Path(path).stem
        tokens = [norm(t) for t in re.split(r"[\s_\-()\[\].,]+", stem)]
        tokens = [t for t in tokens if len(t) >= 2 and not t.isdigit()]
        whole = norm(stem)
        best, best_score = None, 0.0
        for h in self.hospitals():
            nh = norm(h)
            if len(nh) >= 2 and nh in whole:
                score = len(nh) + 100            # 병원명 전체가 들어 있으면 최우선
            else:
                score = max((len(t) for t in tokens if t in nh), default=0)
            if score > best_score:
                best, best_score = h, score
        if not best:
            return None, None
        pharma = None
        for p in self.hospital_pharmas(best):
            if len(norm(p)) >= 2 and norm(p) in whole and (pharma is None or len(p) > len(pharma)):
                pharma = p
        return best, pharma


# ── 쓰기 ─────────────────────────────────────────────────────────────────

def _year_matches(ws, sc, r, year):
    """연도 열은 입력 연도로 적힌 줄(1월에 넣는 12월분)도 있어서, 적힌 값이나 계산한 처방 연도 중 하나가 맞으면 된다."""
    y = ws.cell(r, sc.year).value
    period = rxmonth.period_of(y, _text(ws, r, sc.rx_month), _text(ws, r, sc.input_month))
    return y == year or (period is not None and period[0] == year)


def mark_done(path, hospital, month, year, pharma, input_month=None, manager_hint=None, status=DONE, note=None):
    """저장한 사진 1장을 엑셀 파일(path)에 반영한다. status는 '입력완료'(기본) 또는 '정산불가'.
    해당 병원·처방월·제약사의 빈 줄(없으면 통계없음·통계이월 줄) 중 첫 줄을 status로 바꾸고,
    없으면(새 제약사 / 같은 제약사 추가 사진) 같은 건의 마지막 줄 바로 아래에, 그런 줄도 없으면 맨 아래에 새 줄을 넣는다.
    note: None이면 특이사항 칸을 건드리지 않고, 글자(빈 글자 포함)면 그대로 쓴다 (빈 글자 = 지움).
    반환: ("updated"|"added", 줄 번호)."""
    wb = openpyxl.load_workbook(path)                    # 수식·데이터검증 유지를 위해 read_only 아님
    ws = _sheet(wb)
    sc = Schema.of(ws)
    last, free, waiting, last_same, manager = 1, None, None, None, manager_hint
    for r in range(2, ws.max_row + 1):
        host = ws.cell(r, sc.hospital).value
        if not host:
            continue
        last = r
        if hospital_key(str(host).strip()) != hospital_key(hospital):
            continue
        manager = ws.cell(r, sc.manager).value or manager
        if (rxmonth.same(_text(ws, r, sc.rx_month), month) and _year_matches(ws, sc, r, year)
                and norm(clean_pharma(_text(ws, r, sc.pharma))) == norm(pharma)):
            last_same = r
            now = ws.cell(r, sc.status).value
            if free is None and now not in FINISHED:
                free = r
            if waiting is None and now in PROVISIONAL:
                waiting = r
    free = free or waiting
    if free is not None:
        ws.cell(free, sc.status).value = status
        ws.cell(free, sc.mark).value = 1
        if not ws.cell(free, sc.input_month).value and input_month:
            ws.cell(free, sc.input_month).value = input_month
        result = ("updated", free)
    else:
        n = insert_row_after(ws, sc, last_same or last)
        for col, val in ((sc.year, year), (sc.manager, manager), (sc.status, status), (sc.hospital, hospital),
                         (sc.rx_month, month), (sc.input_month, input_month), (sc.pharma, pharma), (sc.mark, 1)):
            ws.cell(n, col).value = val                  # 제약사명 끝에 번호는 붙이지 않는다 (줄 수 = 건수)
        result = ("added", n)
    if note is not None:
        ws.cell(result[1], sc.note).value = note.strip() or None
    wb.calculation.fullCalcOnLoad = True
    _save_safely(wb, path)
    wb.close()
    return result


def _month_plan(ws, sc, input_month):
    """새 작업 엑셀에 담을 줄 [(원본 줄 번호, 'keep'|'next'|'same')].
    keep = 그대로, next = 처방월을 한 달 올린 새 줄, same = 처방월을 그대로 둔 새 줄(이월·밀린 건)."""
    def latest_year(rows):
        years = [ws.cell(r, sc.year).value for r in rows if isinstance(ws.cell(r, sc.year).value, int)]
        return [r for r in rows if ws.cell(r, sc.year).value == max(years)] if years else rows

    def case(r):
        return (hospital_key(_text(ws, r, sc.hospital)), rxmonth.parse(_text(ws, r, sc.rx_month)),
                norm(clean_pharma(_text(ws, r, sc.pharma))))

    def late(r):
        return rxmonth.is_late(_text(ws, r, sc.rx_month), _text(ws, r, sc.input_month))

    def still_due(r):
        status = ws.cell(r, sc.status).value
        return status == CARRIED or (late(r) and status not in FINISHED)

    data = [r for r in range(2, ws.max_row + 1) if ws.cell(r, sc.hospital).value]
    this = latest_year([r for r in data if _text(ws, r, sc.input_month) == input_month])
    month = rxmonth.parse(input_month)
    prev = []
    if month:
        before = rxmonth.label(month - 1 or 12)
        prev = latest_year([r for r in data if rxmonth.same(_text(ws, r, sc.input_month), before)])
    if this:                                                # 이번 달 줄이 이미 있으면 그것 + 아직 없는 이월 건
        have = {case(r) for r in this}
        return [(r, "keep") for r in this] + [(r, "same") for r in prev if still_due(r) and case(r) not in have]
    plan = []
    for r in prev:
        if not late(r):
            plan.append((r, "next"))
        if still_due(r):
            plan.append((r, "same"))
    return plan


def create_work_file(base_path, work_path, input_month, header_only=False):
    """기본파일(또는 지난달 작업 엑셀)에서 '이번 달 정산분(입력월 = input_month, 가장 최근 연도)'만 담은 작업 엑셀을 만든다.
    나머지 달 데이터는 빼서 이번 달 입력분만 보이게 한다 (서식·수식·상태 드롭다운 유지). 담은 줄 수를 반환.

    이번 달 줄이 아직 없으면 전월 입력분에서 이어 온다:
      - 평소 줄(처방월 = 전월의 전달)은 처방월·입력월을 한 달씩 올린 새 줄로
      - 통계이월 줄, 아직 처리 안 한 늦은 줄은 처방월을 그대로 둔 새 줄로 (할 일로 남는다)
      - 이미 처리한 늦은 줄은 이어 오지 않는다"""
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = openpyxl.load_workbook(base_path)
    ws = _sheet(wb)
    sc = Schema.of(ws)
    plan = [] if header_only else _month_plan(ws, sc, input_month)
    wrap = rxmonth.parse(input_month) == 1                  # 12월 → 1월이면 연도도 한 해 올림
    ncol = ws.max_column
    # 한 원본 줄이 두 줄(평소 줄 + 이월 줄)이 될 수 있어, 원본을 먼저 떠 둔 뒤 위에서부터 쓴다
    source = {r: [(c.value, copy.copy(c._style) if c.has_style else None) for c in (ws.cell(r, n) for n in range(1, ncol + 1))]
              for r, _ in plan}
    for i, (r, _) in enumerate(plan, start=2):
        for n, (value, style) in enumerate(source[r], start=1):
            d = ws.cell(i, n)
            d.value = value
            if style is not None:
                d._style = copy.copy(style)
    first_extra = len(plan) + 2
    if ws.max_row >= first_extra:
        ws.delete_rows(first_extra, ws.max_row - first_extra + 1)
    for i, (_, how) in enumerate(plan, start=2):
        v = ws.cell(i, sc.combined).value
        if isinstance(v, str) and v.startswith("=CONCATENATE"):
            ws.cell(i, sc.combined).value = sc.combined_formula(i)      # 통합 수식 줄 번호 맞춤
        if how == "keep":
            continue
        rx = rxmonth.parse(ws.cell(i, sc.rx_month).value)
        if how == "next" and rx:
            ws.cell(i, sc.rx_month).value = rxmonth.label(rx % 12 + 1)
        ws.cell(i, sc.input_month).value = input_month
        y = ws.cell(i, sc.year).value
        if wrap and isinstance(y, int):
            ws.cell(i, sc.year).value = y + 1
        ws.cell(i, sc.status).value = None
        ws.cell(i, sc.mark).value = None
    status_formula = next((dv.formula1 for dv in ws.data_validations.dataValidation
                           if dv.type == "list" and dv.formula1 and DONE in dv.formula1), None)
    ws.data_validations.dataValidation = []
    if status_formula:
        dv = DataValidation(type="list", formula1=status_formula, allow_blank=True)
        col = get_column_letter(sc.status)
        dv.add(f"{col}2:{col}2000")
        ws.add_data_validation(dv)
    ws.auto_filter.ref = f"A1:{get_column_letter(ncol)}{max(2, len(plan) + 1)}"
    wb.calculation.fullCalcOnLoad = True
    _save_safely(wb, work_path)
    wb.close()
    return len(plan)


@dataclass
class Row:
    """작업 엑셀의 한 줄 (알림 화면이 보는 값)."""
    manager: str
    hospital: str
    pharma: str
    status: str
    rx_month: str = ""

    @property
    def done(self):
        return self.status in FINISHED


def read_month_rows(path, month):
    """입력월이 `month`(정수)월인 줄들 [Row]. 엑셀이 열려 있어도 읽히도록 임시 복사본을 읽는다. 읽기 전용."""
    tmp = Path(tempfile.mkdtemp()) / "w.xlsx"
    try:
        shutil.copy2(path, tmp)
        wb = openpyxl.load_workbook(tmp, read_only=True, data_only=True)
        try:
            it = _sheet(wb).iter_rows(values_only=True)
            sc = Schema(next(it, ()))
            out = []
            for r in it:
                def g(col):
                    v = r[col - 1] if col <= len(r) else None
                    return "" if v is None else str(v).strip()
                if rxmonth.parse(g(sc.input_month)) != month or not g(sc.pharma):
                    continue
                out.append(Row(g(sc.manager), g(sc.hospital), clean_pharma(g(sc.pharma)), g(sc.status), g(sc.rx_month)))
            return out
        finally:
            wb.close()
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


def carry_note(old, rx_month, input_month):
    """통계이월 때 특이사항에 적는 글 'mm월 통계 다음달로 이월' (mm = 처방월, 비어 있으면 입력월의 전달). 있던 메모 뒤에 덧붙인다."""
    rx, im = rxmonth.parse(rx_month), rxmonth.parse(input_month)
    month = rx or (im and (im - 2) % 12 + 1)
    new = f"{rxmonth.label(month)} 통계 다음달로 이월" if month else "통계 다음달로 이월"
    old = (old or "").strip()
    if not old:
        return new
    return old if new in old else f"{old} / {new}"


def fix_row(path, old, hospital, month, year, pharma, input_month=None, manager_hint=None, status=DONE, note=None):
    """이미 만든 사진을 고쳐 저장했을 때, 틀린 이름(old=(병원, 처방월, 제약사))으로 기록된 줄을 바로잡는다.
    - 새 이름의 미완료 줄이 있으면 그 줄을 status 로 바꾸고, 틀린 줄은 미처리(상태 비움)로 되돌린다.
    - 없으면 틀린 줄의 병원·처방월·제약사를 새 이름으로 고친다 (줄 수는 그대로).
    - 틀린 줄을 못 찾으면(다른 달 엑셀 등) 보통 저장처럼 mark_done.
    반환: ("updated"|"added", 줄 번호)."""
    oh, om, op = old
    wb = openpyxl.load_workbook(path)
    try:
        ws = _sheet(wb)
        sc = Schema.of(ws)
        old_row = new_free = None
        for r in range(2, ws.max_row + 1):
            host = ws.cell(r, sc.hospital).value
            if not host:
                continue
            if (hospital_key(str(host).strip()) == hospital_key(oh) and rxmonth.same(_text(ws, r, sc.rx_month), om)
                    and _year_matches(ws, sc, r, year) and norm(clean_pharma(_text(ws, r, sc.pharma))) == norm(op)
                    and ws.cell(r, sc.status).value in FINISHED):
                old_row = r                                   # 가장 아래(최근) 줄
            if (hospital_key(str(host).strip()) == hospital_key(hospital) and rxmonth.same(_text(ws, r, sc.rx_month), month)
                    and _year_matches(ws, sc, r, year) and norm(clean_pharma(_text(ws, r, sc.pharma))) == norm(pharma)
                    and ws.cell(r, sc.status).value not in FINISHED and new_free is None):
                new_free = r
        if old_row is None:
            wb.close()
            return mark_done(path, hospital, month, year, pharma, input_month, manager_hint, status, note)
        same_name = (hospital_key(oh) == hospital_key(hospital) and rxmonth.same(om, month) and norm(op) == norm(pharma))
        if new_free is not None and not same_name:
            row = new_free
            ws.cell(old_row, sc.status).value = None
            ws.cell(old_row, sc.mark).value = None
            if not ws.cell(row, sc.input_month).value and input_month:
                ws.cell(row, sc.input_month).value = input_month
        else:
            row = old_row
            if not same_name:
                ws.cell(row, sc.hospital).value = hospital
                ws.cell(row, sc.rx_month).value = month
                ws.cell(row, sc.pharma).value = pharma
        ws.cell(row, sc.status).value = status
        ws.cell(row, sc.mark).value = 1
        if note is not None:
            ws.cell(row, sc.note).value = note.strip() or None
        wb.calculation.fullCalcOnLoad = True
        _save_safely(wb, path)
        return ("updated", row)
    finally:
        wb.close()


def set_status(path, month, manager, hospital, pharma, status):
    """입력월이 `month`월이고 (담당자·병원·제약사)가 같은 줄 중 아직 처리 안 된 줄의 상태를 status로 바꾼다 (I열=1,
    통계이월이면 특이사항도). 반환: 바꾼 줄 수. 엑셀이 열려 있어 못 쓰면 PermissionError."""
    wb = openpyxl.load_workbook(path)                     # 수식·데이터검증 유지를 위해 read_only 아님
    try:
        ws = _sheet(wb)
        sc = Schema.of(ws)
        n = 0
        for r in range(2, ws.max_row + 1):
            if (rxmonth.parse(_text(ws, r, sc.input_month)) != month or _text(ws, r, sc.manager) != manager
                    or _text(ws, r, sc.hospital) != hospital or norm(clean_pharma(_text(ws, r, sc.pharma))) != norm(pharma)
                    or _text(ws, r, sc.status) in FINISHED):
                continue
            ws.cell(r, sc.status).value = status
            ws.cell(r, sc.mark).value = 1
            if status == CARRIED:
                ws.cell(r, sc.note).value = carry_note(_text(ws, r, sc.note), _text(ws, r, sc.rx_month),
                                                       _text(ws, r, sc.input_month))
            n += 1
        if n:
            wb.calculation.fullCalcOnLoad = True
            _save_safely(wb, path)
        return n
    finally:
        wb.close()


def month_status(rows, hospital, month, year):
    """MasterExcel.rows 에서 그 병원·처방월(처방 연도 year)의 제약사별 상태 목록 {norm(제약사): [상태 문자열, ...]}.
    줄 하나가 사진 한 장이라, 목록 길이가 건수이고 FINISHED 인 것이 처리 끝난 수다."""
    m = rxmonth.parse(month)
    out = {}
    for r in rows:
        if hospital_key(r["hospital"]) != hospital_key(hospital) or not rxmonth.same(r["rx_month"], m):
            continue
        period = rxmonth.period_of(r["year"], r["rx_month"], r["input_month"])
        if r["year"] != year and not (period and period[0] == year):
            continue
        out.setdefault(norm(r["pharma"]), []).append(str(r["status"] or "").strip())
    return out


def set_nostats(path, hospital, month, year, pharma, on, input_month=None, manager_hint=None):
    """그 병원·처방월·제약사를 '통계없음'으로 표시(on)하거나 되돌린다(off).
    on: 처리 안 된 줄(통계이월 포함)을 모두 통계없음으로. 그 건의 줄이 하나도 없으면 새 줄을 넣는다.
        입력완료·정산불가 줄은 건드리지 않는다.
    off: 통계없음 줄을 미처리(상태 비움)로 되돌린다.
    반환: 바꾸거나 넣은 줄 수."""
    wb = openpyxl.load_workbook(path)
    try:
        ws = _sheet(wb)
        sc = Schema.of(ws)
        same = [r for r in range(2, ws.max_row + 1)
                if ws.cell(r, sc.hospital).value
                and hospital_key(_text(ws, r, sc.hospital)) == hospital_key(hospital)
                and rxmonth.same(_text(ws, r, sc.rx_month), month) and _year_matches(ws, sc, r, year)
                and norm(clean_pharma(_text(ws, r, sc.pharma))) == norm(pharma)]
        if on and not same:
            mark_done(path, hospital, month, year, pharma, input_month, manager_hint, NOSTATS)
            return 1
        if on:
            todo = [r for r in same if _text(ws, r, sc.status) not in (DONE, NOSETTLE, NOSTATS)]
        else:
            todo = [r for r in same if _text(ws, r, sc.status) == NOSTATS]
        for r in todo:
            ws.cell(r, sc.status).value = NOSTATS if on else None
            ws.cell(r, sc.mark).value = 1 if on else None
            if on and input_month and not ws.cell(r, sc.input_month).value:
                ws.cell(r, sc.input_month).value = input_month
        if todo:
            wb.calculation.fullCalcOnLoad = True
            _save_safely(wb, path)
        return len(todo)
    finally:
        wb.close()


def set_notes(path, hospital, pharma, text):
    """엑셀(path)에서 그 병원·제약사 줄들의 특이사항을 text로 바꾼다 (월 무관). 바꾼 줄 수 반환."""
    wb = openpyxl.load_workbook(path)
    ws = _sheet(wb)
    sc = Schema.of(ws)
    n = 0
    for r in range(2, ws.max_row + 1):
        if pair_matches(ws, sc, r, hospital, pharma):
            ws.cell(r, sc.note).value = text or None
            n += 1
    if n:
        _save_safely(wb, path)
    wb.close()
    return n


def merge_into_base(work_path: str, base_path: str):
    """작업 엑셀의 처리 끝난 줄(FINISHED)을 기본파일에 반영한다.
    같은 건((연도, 병원, 처방월, 제약사))이면서 입력월이 같은(기본파일 쪽이 비어 있어도 됨) 줄끼리 하나씩 짝짓는다:
    이미 끝난 줄과 먼저(통계없음·통계이월이던 줄은 새 상태로 갱신), 다음은 미완료 줄을 채우고(입력월이 비면 채움),
    모자라면 같은 건 마지막 줄 바로 아래(없으면 맨 아래)에 새 줄을 넣는다. 여러 번 실행해도 중복 추가가 없다.
    작업본에서 고친 특이사항은 기본파일의 같은 건 마지막 줄에 반영한다. 하루 한 번 백업을 남긴다.
    반환: (상태변경 수, 추가 수)."""
    base = Path(base_path)
    bak = base.parent / "백업" / f"{base.stem}_({datetime.date.today():%y%m%d}){base.suffix}"
    if not bak.exists():
        bak.parent.mkdir(exist_ok=True)
        shutil.copy2(base, bak)

    wwb = openpyxl.load_workbook(work_path, data_only=False)
    wws = _sheet(wwb)
    bwb = openpyxl.load_workbook(base_path)
    bws = _sheet(bwb)
    ws_sc, bs_sc = Schema.of(wws), Schema.of(bws)

    brows = defaultdict(list)                  # 건 -> 기본파일 줄 번호들
    last = 1
    for r in range(2, bws.max_row + 1):
        if bws.cell(r, bs_sc.hospital).value:
            last = r
            brows[row_key(bws, bs_sc, r)].append(r)
    wrows = defaultdict(list)                  # 건 -> 작업본의 처리 끝난 줄들
    for r in range(2, wws.max_row + 1):
        if wws.cell(r, ws_sc.hospital).value and wws.cell(r, ws_sc.status).value in FINISHED:
            wrows[row_key(wws, ws_sc, r)].append(r)

    def fits(b, w):                            # 같은 입력월의 줄인가 (기본파일에 입력월이 비어 있으면 아무 달이나)
        bm, wm = _text(bws, b, bs_sc.input_month), _text(wws, w, ws_sc.input_month)
        return not bm or bm == wm or rxmonth.same(bm, wm)

    updated = added = 0
    for k, wlist in wrows.items():
        rows = brows.get(k, [])
        todo = list(wlist)                     # 기본파일에 아직 짝이 없는 작업본 줄들
        closed = [b for b in rows if bws.cell(b, bs_sc.status).value in FINISHED]
        for exact in (True, False):            # 상태까지 같은 줄끼리 먼저 짝짓는다
            for b in list(closed):
                now = bws.cell(b, bs_sc.status).value
                w = next((w for w in todo if fits(b, w) and (not exact or wws.cell(w, ws_sc.status).value == now)), None)
                if w is None:
                    continue
                closed.remove(b)
                todo.remove(w)
                if not exact and now in PROVISIONAL:
                    bws.cell(b, bs_sc.status).value = wws.cell(w, ws_sc.status).value
                    updated += 1
        for b in [b for b in rows if bws.cell(b, bs_sc.status).value not in FINISHED]:
            w = next((w for w in todo if fits(b, w)), None)
            if w is None:
                continue
            todo.remove(w)
            bws.cell(b, bs_sc.status).value = wws.cell(w, ws_sc.status).value
            bws.cell(b, bs_sc.mark).value = 1
            if not bws.cell(b, bs_sc.input_month).value:
                bws.cell(b, bs_sc.input_month).value = wws.cell(w, ws_sc.input_month).value
            updated += 1
        for r in todo:
            n = insert_row_after(bws, bs_sc, max(rows) if rows else last)
            for kk, lst in brows.items():      # 끼워 넣은 만큼 뒤 줄 번호 밀기
                brows[kk] = [x + 1 if x >= n else x for x in lst]
            rows = brows[k] = sorted(brows.get(k, []) + [n])
            last += 1
            for wc, bc in zip(ws_sc.copy_cols, bs_sc.copy_cols):
                bws.cell(n, bc).value = wws.cell(r, wc).value
            added += 1

    latest_row = {}
    for r in range(2, bws.max_row + 1):
        if bws.cell(r, bs_sc.hospital).value:
            latest_row[row_key(bws, bs_sc, r)] = r
    notes = {row_key(wws, ws_sc, r): str(wws.cell(r, ws_sc.note).value).strip()
             for r in range(2, wws.max_row + 1)
             if wws.cell(r, ws_sc.hospital).value and wws.cell(r, ws_sc.note).value}
    for k, text in notes.items():
        b = latest_row.get(k)
        if b and _text(bws, b, bs_sc.note) != text:
            bws.cell(b, bs_sc.note).value = text
    bwb.calculation.fullCalcOnLoad = True
    _save_safely(bwb, base_path)
    wwb.close()
    bwb.close()
    return updated, added


def clean_names(path: str, backup_dir=None) -> int:
    """제약사명 열의 끝 번호('명문제약 (2)', '명문제약2')를 모두 지운다. 지운 셀 수를 반환(0이면 파일을 건드리지 않음)."""
    wb = openpyxl.load_workbook(path)
    ws = _sheet(wb)
    sc = Schema.of(ws)
    todo = []
    for r in range(2, ws.max_row + 1):
        v = ws.cell(r, sc.pharma).value
        if isinstance(v, str) and clean_pharma(v) != v.strip():
            todo.append((r, clean_pharma(v)))
    if not todo:
        wb.close()
        return 0
    src = Path(path)
    bdir = Path(backup_dir) if backup_dir else src.parent / "백업"
    bdir.mkdir(exist_ok=True)
    shutil.copy2(src, bdir / f"{src.stem}_번호제거전_({datetime.date.today():%y%m%d}){src.suffix}")
    for r, name in todo:
        ws.cell(r, sc.pharma).value = name
    wb.calculation.fullCalcOnLoad = True
    _save_safely(wb, path)
    wb.close()
    return len(todo)


def work_excel_path(out_dir, today=None):
    """JPG 저장 폴더의 이번 달 작업 엑셀: 1.통계입력_yymm.xlsx (예전 이름 통계입력_yymm.xlsx 가 있으면 새 이름으로 바꿔 이어 쓴다).
    폴더가 정해지지 않았으면 None."""
    if not out_dir:
        return None
    ym = f"{today or datetime.date.today():%y%m}"
    new, old = Path(out_dir) / f"1.통계입력_{ym}.xlsx", Path(out_dir) / f"통계입력_{ym}.xlsx"
    if old.exists() and not new.exists():
        try:
            old.rename(new)
        except OSError:
            return old                      # 열려 있어 못 바꾸면 이번에는 예전 이름 그대로 쓴다
    return new


def _carry_source(base, work):
    """새 작업 엑셀의 원본. 지난달 작업 엑셀이 있으면 그것(통계완료 전이어도 전월 입력분이 다 들어 있다), 없으면 기본파일."""
    first = datetime.date.today().replace(day=1)
    prev = work_excel_path(Path(work).parent, first - datetime.timedelta(days=1))
    return prev if prev.exists() and prev != Path(work) else base


# ── 장부: 화면이 쓰는 단 하나의 입구 ─────────────────────────────────────

LedgerEvent = namedtuple("LedgerEvent", "kind message")     # kind: "done" | "note" | "status" | "error"


class Ledger:
    """기본파일(이력) + 이번 달 작업 엑셀을 묶어 다룬다.

    쓰기(입력완료 표시·메모)는 한 줄 스레드에서 차례로 처리해 화면이 멈추지 않는다.
    화면은 주기적으로 poll() 해서 끝난 일의 결과를 받는다. 같은 사진을 같은 이름으로 다시 저장하면 중복 반영하지 않는다.
    """

    def __init__(self, base_path):
        self.base = Path(base_path)
        self.work = None                       # 이번 달 작업 엑셀 경로 (없을 수 있음)
        self.previous = None                   # 작업 엑셀을 새로 만들 때 이어 올 지난달 작업 엑셀 (모르면 None)
        self._base_master = None
        self._master = None
        self._work_master = None              # 이번 달 작업 엑셀만 (처리 상태 표시용)
        self._jobs = queue.Queue()
        self._events = queue.Queue()
        self._marked = {}                      # 사진 -> 이미 반영한 (병원, 월, 제약사)
        self.hidden = set()                    # 병원별로 목록에서 지운 제약사 (memo_key) — 새로 저장하면 다시 나타난다
        self.pending = 0
        threading.Thread(target=self._run, daemon=True).start()

    # 이력
    @property
    def master(self):
        if self._master is not None:
            self._master.hidden = self.hidden            # 항상 최신 '지운 목록'을 따르게 한다
        return self._master

    def is_new_pair(self, hospital, pharma):
        """기본파일 이력에 그 병원×제약사 조합이 없으면 True (이번 달 작업본에만 있는 것도 새것으로 본다). 기본파일을 못 읽었으면 False."""
        if not self._base_master:
            return False
        k = memo_key(hospital, pharma)
        return not any(memo_key(r["hospital"], r["pharma"]) == k for r in self._base_master.rows)

    def month_status(self, hospital, month, year):
        """이번 달 작업 엑셀에서 그 병원·처방월의 제약사별 상태 목록 (규칙은 month_status). 작업 엑셀이 없으면 {}."""
        return month_status(self._work_master.rows, hospital, month, year) if self._work_master else {}

    def load(self):
        """기본파일을 (다시) 읽는다. 실패하면 예외."""
        self._base_master = MasterExcel(str(self.base))
        self._rebuild()

    def set_work_path(self, path, previous=None):
        self.work = Path(path) if path else None
        self.previous = Path(previous) if previous else None
        self._rebuild()

    def _rebuild(self):
        self._work_master = None
        if not self._base_master:
            return
        self._master = self._base_master
        if self.work and self.work.exists():
            try:
                self._work_master = MasterExcel(str(self.work))
                self._master = self._base_master.merged_with(self._work_master)
            except Exception:
                pass

    # 쓰기 (백그라운드)
    def record_done(self, photo, hospital, month, year, pharma, input_month, status=DONE, note=None, old=None):
        """사진 한 장을 입력완료(또는 정산불가)로 반영하도록 맡긴다. 이미 같은 내용으로 반영했으면 False.
        old=(병원, 처방월, 제약사): 이미 만든 사진을 고친 것이면 틀린 이름의 줄을 바로잡는다 (fix_row)."""
        key = (hospital, month, pharma, status)
        self.hidden.discard(memo_key(hospital, pharma))      # 지웠던 제약사도 새로 저장하면 다시 목록에 나타난다
        if self._marked.get(photo) == key:
            return False
        self._marked[photo] = key
        mgr = self._master.manager_of(hospital) if self._master else None
        self.pending += 1
        self._jobs.put(("done", photo, key, self.work, year, input_month, (mgr, note, self.previous, old)))
        return True

    def set_note(self, hospital, pharma, text):
        """특이사항을 이번 달 작업 엑셀에 반영하도록 맡긴다 (작업 엑셀이 아직 없으면 할 일 없음 → False)."""
        if not (self.work and self.work.exists()):
            return False
        self.pending += 1
        self._jobs.put(("note", None, (hospital, pharma, text), self.work, None, None, None))
        return True

    def set_nostats(self, hospital, month, year, pharma, on, input_month):
        """특이사항의 '통계없음' 체크를 작업 엑셀에 반영하도록 맡긴다 (작업 엑셀이 없으면 새로 만든다)."""
        if on:
            self.hidden.discard(memo_key(hospital, pharma))
        else:
            for photo, key in list(self._marked.items()):    # 되돌린 뒤 같은 사진을 다시 저장해도 반영되게
                if key[0] == hospital and norm(key[2]) == norm(pharma):
                    del self._marked[photo]
        mgr = self._master.manager_of(hospital) if self._master else None
        self.pending += 1
        self._jobs.put(("status", None, (hospital, month, pharma, on), self.work, year, input_month,
                        (mgr, None, self.previous, None)))

    def poll(self):
        """끝난 일의 결과를 모두 꺼낸다 (화면 스레드에서 호출). 이력이 바뀌었으면 self.master 도 갱신돼 있다."""
        out = []
        try:
            while True:
                kind, photo, key, payload = self._events.get_nowait()
                self.pending -= 1
                if kind == "status":
                    count, work_master = payload
                    self._work_master = work_master
                    self._master = (self._base_master.merged_with(work_master) if self._base_master else work_master)
                    what = "통계없음 표시" if key[3] else "통계없음 해제"
                    out.append(LedgerEvent("status", f"{key[0]} / {key[2]} {what} ({count}줄)"))
                elif kind == "done":
                    result, work_master = payload
                    self._work_master = work_master
                    self._master = (self._base_master.merged_with(work_master) if self._base_master else work_master)
                    out.append(LedgerEvent("done", f"{self.work.name if self.work else ''} {result[1]}행 "
                                                   + (f"{key[3]}로 변경" if result[0] == "updated" else f"{key[3]} 새 행 추가")))
                elif kind == "note":
                    out.append(LedgerEvent("note", ""))
                else:
                    if photo is not None and self._marked.get(photo) == key:
                        del self._marked[photo]            # 다시 저장하면 다시 반영되게
                    out.append(LedgerEvent("error", payload))
        except queue.Empty:
            pass
        return out

    def wait(self):
        """진행 중인 쓰기가 모두 끝날 때까지 기다린다 (창 닫기 직전)."""
        self._jobs.join()

    def complete(self):
        """통계완료: 작업 엑셀의 내용을 기본파일에 병합한다. 반영 중인 일이 있으면 RuntimeError. (상태변경 수, 추가 수) 반환."""
        if self.pending:
            raise RuntimeError("엑셀에 반영 중인 저장 건이 있습니다.")
        if not (self.work and self.work.exists()):
            raise FileNotFoundError("반영할 통계입력 엑셀이 없습니다.")
        result = merge_into_base(str(self.work), str(self.base))
        self.load()
        return result

    def _run(self):
        while True:
            kind, photo, key, work, year, input_month, mgr = self._jobs.get()
            try:
                if kind == "note":
                    set_notes(str(work), *key)
                    self._events.put(("note", None, None, None))
                else:
                    hospital, month, pharma, status = key          # kind "status" 면 마지막 값은 켜기/끄기
                    mgr, note, previous, old = mgr
                    if not work.exists():
                        work.parent.mkdir(parents=True, exist_ok=True)
                        source = previous if previous and previous.exists() else _carry_source(self.base, work)
                        create_work_file(str(source), str(work), input_month)   # 이번 달 정산분(없으면 전월분 복사)으로 시작
                    if kind == "status":
                        count = set_nostats(str(work), hospital, month, year, pharma, status, input_month, mgr)
                        self._events.put(("status", None, key, (count, MasterExcel(str(work)))))
                        continue
                    if old:
                        result = fix_row(str(work), old, hospital, month, year, pharma, input_month, mgr, status, note)
                    else:
                        result = mark_done(str(work), hospital, month, year, pharma, input_month, mgr, status, note)
                    self._events.put(("done", photo, key, (result, MasterExcel(str(work)))))
            except PermissionError:
                self._events.put(("error", photo, key, f"{Path(work).name} 이(가) 열려 있습니다. 닫고 다시 저장하세요."))
            except Exception as e:
                self._events.put(("error", photo, key, str(e)))
            finally:
                self._jobs.task_done()
