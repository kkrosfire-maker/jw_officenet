"""한 번에 정산: 전체 원본 → 네오벤타 처방내역 → 정산서.

검토 항목을 사람에게 묻지 않고 정해진 규칙으로 처리한 뒤, 무엇을 그렇게 처리했는지 돌려준다.
원본 파일들은 고치지 않는다.
"""
from __future__ import annotations

import shutil
from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import openpyxl

from . import apply as apply_mod
from . import converter as conv
from . import lawdata, writer
from .config import APP_DIR, DATA_DIR
from .final_db import load_final_db
from .master import Product
from .utils import clean_str, code_key, desktop_dir, normalize_name, suggest_final_name

WORK_DIR = DATA_DIR / "work"
UNKNOWN_THRESHOLD = 100_000                        # 최소 인정금액을 모르는 제약사에 임시 적용


@dataclass
class AutoReport:
    history_path: Path
    settlement_path: Optional[Path] = None
    months: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)   # 확인해 볼 것


def _headers(ws) -> dict[str, int]:
    result: dict[str, int] = {}
    for i, cell in enumerate(ws[1]):
        name = clean_str(cell.value)
        if name and name not in result:
            result[name] = i
    return result


def raw_clients(path) -> dict[str, str]:
    """원본에 있는 거래처 {사업자번호: 병원명}."""
    result: dict[str, str] = {}
    for sheet in lawdata.sheet_names(path):
        try:
            rows = lawdata.load_sheet(path, sheet)
        except lawdata.LawdataError:
            continue
        for r in rows:
            if r.사업자등록번호:
                result[r.사업자등록번호] = r.거래처
    return result


def manager_master() -> Path:
    """담당자 기준 파일(전 프로그램 공통). 이 프로그램 폴더의 상위에서 찾는다."""
    for parent in APP_DIR.parents:
        path = parent / "work_rx_rawdata_converter" / "담당자_기준.xlsx"
        if path.exists():
            return path
    raise FileNotFoundError("담당자_기준.xlsx 를 찾지 못했습니다. (work_rx_rawdata_converter 폴더)")


def _digits(value) -> str:
    return "".join(c for c in clean_str(value) if c.isdigit())


def split_clients(in_raw: dict[str, str], path=None) -> tuple[dict, dict]:
    """원본의 거래처를 담당자 기준 파일과 맞춘다. (담당자가 네오벤타인 곳, 기준 파일에 없거나 담당자가 빈 곳)"""
    wb = openpyxl.load_workbook(path or manager_master(), data_only=True, read_only=True)
    try:
        ws = wb["거래처별 담당자"]
        ws.reset_dimensions()
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    for n, row in enumerate(rows[:10]):
        keys = ["".join(clean_str(v).split()) for v in row]
        if "사업자번호" in keys and "담당자" in keys:
            biz, who = keys.index("사업자번호"), keys.index("담당자")
            break
    else:
        raise ValueError("담당자 기준 파일에서 '사업자번호·담당자' 머리글을 찾지 못했습니다.")
    managers: dict[str, str] = {}
    for row in rows[n + 1:]:
        if len(row) > max(biz, who) and _digits(row[biz]):
            key = _digits(row[biz])
            managers[key] = managers.get(key) or clean_str(row[who])     # 위쪽 줄 우선
    mine = {k: v for k, v in in_raw.items() if "네오벤타" in managers.get(_digits(k), "")}
    unknown = {k: v for k, v in in_raw.items() if not managers.get(_digits(k))}
    return mine, unknown


def _columns(ws) -> list[tuple]:
    """머리글 줄의 (이름, 같은 이름 중 몇 번째) — '수정자' 처럼 겹치는 열이 있다."""
    seen: Counter = Counter()
    out = []
    for cell in ws[1]:
        name = clean_str(cell.value)
        out.append((name, seen[name]))
        seen[name] += 1
    return out


def _template_sheet(book, name):
    """새 달 탭이 따라갈 탭: 다른 탭 중 테두리가 있는 가장 뒤의 것(없으면 가장 뒤의 것)."""
    others = [ws for ws in book.worksheets if ws.title != name]
    framed = [ws for ws in others if ws["A2"].border.left.style]
    return (framed or others or [None])[-1]


def _follow(ws, template) -> None:
    """ws 의 서식(글꼴·테두리·정렬·표시 형식·열 너비·행 높이·틀 고정)을 template 에 맞춘다. 열은 머리글 이름으로 잇는다."""
    source = {key: i for i, key in enumerate(_columns(template), start=1)}
    last = 1
    for col, key in enumerate(_columns(ws), start=1):
        at = source.get(key, last)                  # 앞달에 없던 열은 왼쪽 열의 서식
        last = at
        letter = ws.cell(1, col).column_letter
        width = template.column_dimensions.get(template.cell(1, at).column_letter)
        if width is not None and width.customWidth:
            ws.column_dimensions[letter].width = width.width
        for row in range(1, ws.max_row + 1):
            ws.cell(row, col)._style = copy(template.cell(min(row, 2), at)._style)
    for row in range(1, ws.max_row + 1):
        ws.row_dimensions[row].height = template.row_dimensions[min(row, 2)].height
    ws.freeze_panes = template.freeze_panes


def build_history(raw_path, clients, previous=None, out_dir=None) -> tuple[Path, list[str]]:
    """원본에서 네오벤타 거래처 행만 뽑아 처방월 시트로 담는다. (파일, 이번에 만든 시트들)"""
    source = openpyxl.load_workbook(raw_path, data_only=True)
    if previous:
        book = openpyxl.load_workbook(previous)
    else:
        book = openpyxl.Workbook()
        book.remove(book.active)

    grouped: dict[str, tuple] = {}
    for ws in source.worksheets:
        index = _headers(ws)
        if not {"사업자등록번호", "처방월", "정산월"} <= set(index):
            continue
        header = [c.value for c in ws[1]]
        for row in ws.iter_rows(min_row=2, values_only=True):
            if clean_str(row[index["사업자등록번호"]]) not in clients:
                continue
            month = lawdata.parse_month(row[index["처방월"]])
            if not month:
                continue
            name = f"{int(month[5:7])}월"
            grouped.setdefault(name, (header, [], ws))[1].append(row)
    if not grouped:
        raise lawdata.LawdataError(
            "원본에서 네오벤타 거래처의 처방을 찾지 못했습니다. 거래처 목록과 원본 파일을 확인하세요."
        )

    for name, (header, rows, origin) in grouped.items():
        template = _template_sheet(book, name) if previous else None
        position = None
        if name in book.sheetnames:
            position = book.sheetnames.index(name)
            book.remove(book[name])
        ws = book.create_sheet(name, position)
        ws.append(header)
        for row in rows:
            ws.append(list(row))
        if template is not None:
            _follow(ws, template)
        else:                                       # 처음 만드는 파일은 원본의 머리글 서식
            for col, cell in enumerate(ws[1], start=1):
                cell.font = copy(origin.cell(1, col).font)
                cell.fill = copy(origin.cell(1, col).fill)
                cell.border = copy(origin.cell(1, col).border)
                cell.alignment = copy(origin.cell(1, col).alignment)
                ws.column_dimensions[cell.column_letter].width = 42 if cell.value == "제품" else 14
            for values in ws.iter_rows(min_row=2):
                for col, cell in enumerate(values, start=1):
                    from_ = origin.cell(2, col)
                    cell.font, cell.border = copy(from_.font), copy(from_.border)
                    cell.alignment, cell.number_format = copy(from_.alignment), from_.number_format
            ws.freeze_panes = "A2"

    target = Path(out_dir or desktop_dir()) / f"네오벤타 처방내역_({datetime.now():%y%m%d}).xlsx"
    book.save(target)
    return target, list(grouped)


def _company_incentives(ctx) -> dict[str, tuple]:
    """제약사별 (가장 많이 쓰는 (구간인센, 특별인센), 서로 다른 값의 가짓수)."""
    counts: dict[str, Counter] = {}
    for product in ctx.master.products:
        entry = ctx.rate_table.first(product.보험코드)
        if entry is None or product.제외 or product.구간인센 is None:
            continue
        counts.setdefault(entry.제약사명, Counter())[(product.구간인센, product.특별인센 or 0)] += 1
    return {name: (c.most_common(1)[0][0], len(c)) for name, c in counts.items()}


def register_unknown(law_rows, ctx, checks: list[dict]) -> None:
    """마스터에 없는 제품을 같은 제약사의 인센으로 등록한다(저장은 정산서가 만들어진 뒤)."""
    defaults = _company_incentives(ctx)
    for law in law_rows:
        code = code_key(law.보험코드)
        if not code or ctx.master.by_code(code):
            continue
        entry = ctx.rate_table.first(code)
        name = suggest_final_name(entry.제품명) if entry else law.제품
        # 이름이 정확히 같은 기존 제품이면 코드만 새로 연결한다.
        known = ctx.master.by_alias(law.제품) or next(
            (p for p in ctx.master.products if normalize_name(p.최종제품명) == normalize_name(name)),
            None,
        )
        if known is not None:
            ctx.master.link_code(known, code, law.제품)
            checks.append({"구분": "보험코드 연결", "내용": f"{known.최종제품명} → {code}"})
            continue
        company = entry.제약사명 if entry else law.제조사
        (구간, 특별), kinds = defaults.get(company, ((0, 0), 0))
        ctx.master.upsert(
            Product(보험코드=code, 최종제품명=name, 별칭=[law.제품], 구간인센=구간,
                    특별인센=특별, 메모="자동 등록")
        )
        if not kinds:
            basis = "⚠ 이 제약사의 기존 품목이 없어 0% 적용, 확인 필요"
        elif kinds > 1:
            basis = "⚠ 이 제약사는 품목마다 인센이 달라 확인 필요"
        else:
            basis = "같은 제약사 기준"
        checks.append({
            "구분": "신규 제품",
            "내용": f"{name} ({company}) 구간 {구간 * 100:g}% / 특별 {특별 * 100:g}% — {basis}",
        })


def decide(issue) -> Optional[dict]:
    """검토 항목 하나를 규칙대로 처리한다."""
    if issue.code == conv.DUPLICATE_MONTH:
        return {"action": "replace"}
    if issue.code == conv.PRODUCT_CODE_CHANGED:
        return {"action": "link"}
    if issue.code == conv.PRICE_MISMATCH:
        return {"choice": "rate"}
    if issue.code == conv.VALUE_CHANGED:
        return {"confirmed": True}
    if issue.code in (conv.NOTE_RESTRICTION, conv.EXCLUDED_PRODUCT):
        return {"include": False}
    if issue.code == conv.NOT_IN_RATE_TABLE:
        return {"action": "exclude"}
    if issue.code == conv.RATE_TABLE_DUP:
        return {"row": issue.detail["행"][0]["row"]}
    if issue.code == conv.NO_THRESHOLD:
        return {"value": UNKNOWN_THRESHOLD}
    return None


RULE_TEXT = {
    conv.PRICE_MISMATCH: "요율표 단가를 썼습니다",
    conv.VALUE_CHANGED: "새 값을 적용했습니다",
    conv.NOTE_RESTRICTION: "정산에서 뺐습니다",
    conv.EXCLUDED_PRODUCT: "정산에서 뺐습니다",
    conv.NOT_IN_RATE_TABLE: "정산에서 뺐습니다",
    conv.RATE_TABLE_DUP: "첫 번째 행을 썼습니다",
    conv.NO_THRESHOLD: "임시로 10만원 기준을 적용했습니다",
}


def convert_auto(law_rows, ctx, month, checks: list[dict]):
    decisions: dict = {}
    for _ in range(5):
        result = conv.convert(law_rows, ctx, month, decisions)
        pending = {i.key: decide(i) for i in result.open_issues}
        pending = {k: v for k, v in pending.items() if v is not None}
        if not pending:
            break
        decisions.update(pending)
    if result.open_issues:
        raise RuntimeError(
            "자동으로 처리하지 못했습니다: " + " / ".join(i.message for i in result.open_issues)
        )
    for issue in result.issues:
        if issue.code in RULE_TEXT and issue.key in decisions:
            checks.append({"구분": issue.title, "내용": f"{issue.message} → {RULE_TEXT[issue.code]}"})
    return result, decisions


def run(raw_path, clients, ctx, base_final, previous_history=None, out_dir=None) -> AutoReport:
    """처방내역을 만들고, 정산서에 아직 없는 정산월과 이번 원본의 정산월을 정산한다."""
    out_dir = Path(out_dir or desktop_dir())
    history, new_sheets = build_history(raw_path, clients, previous_history, out_dir)
    report = AutoReport(history_path=history)

    done = set(load_final_db(base_final).months())
    this_time = {
        r.정산월 for sheet in new_sheets for r in lawdata.load_sheet(history, sheet) if r.정산월
    }
    targets: dict[str, str] = {}      # 정산월 → 시트
    for sheet, months in lawdata.scan(history).items():
        for month in months:
            # 지난 정산서의 기간 안팎에서 빠져 있는 달도 함께 채운다.
            missing = month not in done and (not done or month > min(done))
            if month in this_time or missing:
                targets[month] = sheet

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    working = WORK_DIR / "정산_작업본.xlsx"
    shutil.copy2(base_final, working)

    logs = []
    for month in sorted(targets):
        ctx.final_db = load_final_db(working)
        if month not in this_time:
            report.checks.append({
                "구분": "빠진 달 추가",
                "내용": f"지난 정산서에 정산월 {month} 이 없어 함께 만들었습니다.",
            })
        law_rows = lawdata.load_settlement(history, targets[month], month)
        register_unknown(law_rows, ctx, report.checks)
        result, decisions = convert_auto(law_rows, ctx, month, report.checks)
        written = writer.write_settlement(
            working,
            result,
            replace_month=conv.DUPLICATE_MONTH in decisions,
            # 중간 달의 파일은 작업 폴더에 두고, 마지막 달 결과만 바탕화면에 남긴다.
            desktop_out_dir=out_dir if month == max(targets) else WORK_DIR,
            vendor_name=ctx.settings.vendor_name,
        )
        # 다음 달은 방금 만든 결과 위에 이어서 쓴다.
        report.settlement_path = written.desktop_path
        logs.append((result, decisions, month))
        report.months.append({
            "정산월": month,
            "행": written.추가행수,
            "금액": written.금액합계,
            "확정금액": written.확정금액합계,
            "소액처": written.소액처행수,
        })

    # 정산서가 다 만들어진 뒤에야 기준정보와 이력을 저장한다.
    ctx.master.save()
    for result, decisions, month in logs:
        kept = {k: v for k, v in decisions.items() if "value" not in v}   # 임시 최소금액은 저장 안 함
        apply_mod.apply_decisions(ctx, result, kept, settlement_month=month)
    return report
