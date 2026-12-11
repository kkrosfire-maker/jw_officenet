"""최종 엑셀 출력.

두 개를 만든다.
1. **기존 최종 엑셀에 이번 달 행을 추가**한다 (원본을 고치기 전에 data/backup/ 에 백업).
2. **바탕화면에 그 해의 정산분만 담은 파일**을 만든다.
   이름: `정원유니어스 판매정산내역 (YYMM) 네오벤타.xlsx` (YYMM = 정산연월의 다음 달)
"""
from __future__ import annotations

import shutil
from copy import copy
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table

from .config import (
    BACKUP_DIR,
    DATA_DIR,
    FINAL_DETAIL_SHEET,
    FINAL_HEADER_ROW,
    FINAL_SUMMARY_ISSUE_CELL,
    FINAL_SUMMARY_SHEET,
    FINAL_TABLE_NAME,
    ensure_dirs,
)
from .converter import ConversionResult, OutRow
from .slicers import fit_slicers, has_slicers, restore_slicers
from .utils import desktop_dir, month_shift, month_to_date, yymm

AMOUNT_FORMULA = "=DB[[#This Row],[수량]]*DB[[#This Row],[단가]]"
FIXED_FORMULA = "=DB[[#This Row],[금액]]*O{row}"
RATE_FORMULA = "=N{row}+M{row}+L{row}-1%"

SMALL_ACCOUNT_LABEL = "소액처"
FIRST_DATA_ROW = FINAL_HEADER_ROW + 1
LAST_COLUMN = 19


@dataclass
class WriteReport:
    final_path: Path          # 내용을 추가한 기존 최종 엑셀
    desktop_path: Path        # 바탕화면에 만든 그 해 정산 파일
    backup_path: Optional[Path]
    추가행수: int
    교체행수: int
    금액합계: float
    확정금액합계: float
    소액처그룹: int
    소액처행수: int
    슬라이서: int
    표범위: str
    총행수: int
    연도행수: int
    연도: str

    # 이전 이름과의 호환
    @property
    def path(self) -> Path:
        return self.desktop_path


def desktop_file_name(settlement_month: str) -> str:
    """정산월의 다음 달을 이름에 넣는다. '2026-09' → '정원유니어스 판매정산내역 (2610) 네오벤타.xlsx'"""
    return f"정원유니어스 판매정산내역 ({yymm(month_shift(settlement_month, 1))}) 네오벤타.xlsx"


def build_output_path(settlement_month: str, out_dir=None) -> Path:
    base = Path(out_dir) if out_dir else desktop_dir()
    return base / desktop_file_name(settlement_month)


def _row_values(row: OutRow, vendor: str) -> list:
    """OutRow → A~S 값 (K/O/P 수식은 나중에 채운다)."""
    return [
        row.수탁업체명 or vendor,
        month_to_date(row.처방월) if row.처방월 else None,
        month_to_date(row.정산월) if row.정산월 else None,
        row.사업자번호,
        row.병원명,
        row.제약사,
        row.구분,
        row.제품명,
        row.단가,
        row.수량,
        None,                      # K 금액 (수식)
        row.수수료,
        row.구간인센,
        row.특별인센,
        None,                      # O 최종요율 (수식)
        None,                      # P 확정금액 (수식 또는 0)
        None,                      # Q 비고
        None,                      # R 정책1
        SMALL_ACCOUNT_LABEL if row.소액처 else None,
    ]


def _month_text(value) -> str:
    if hasattr(value, "year"):
        return f"{value.year:04d}-{value.month:02d}"
    return str(value or "")


ORIGIN_ROW = LAST_COLUMN   # 읽은 행 값 리스트 끝에 붙이는 '원래 행 번호' 위치


def _read_rows(ws) -> list[list]:
    """DB 표의 기존 행을 읽는다. 각 행 끝(index 19)에 원래 행 번호를 붙인다."""
    rows = []
    for row_idx in range(FIRST_DATA_ROW, ws.max_row + 1):
        values = [ws.cell(row=row_idx, column=c).value for c in range(1, LAST_COLUMN + 1)]
        if any(v is not None and v != "" for v in values):
            rows.append(values + [row_idx])
    return rows


def _style_template(ws):
    # 마지막 행은 손으로 넣은 강조 행(차액 등)일 수 있어, 가장 흔한 서식의 행을 본뜬다.
    seen: dict[tuple, list[int]] = {}
    for row_idx in range(FIRST_DATA_ROW, ws.max_row + 1):
        if ws.cell(row=row_idx, column=3).value is None:
            continue
        key = tuple(tuple(ws.cell(row=row_idx, column=c)._style) for c in range(1, LAST_COLUMN + 1))
        seen.setdefault(key, []).append(row_idx)
    if not seen:
        return None, None
    last = max(seen.values(), key=len)[-1]
    styles = [copy(ws.cell(row=last, column=c)._style) for c in range(1, LAST_COLUMN + 1)]
    formats = [ws.cell(row=last, column=c).number_format for c in range(1, LAST_COLUMN + 1)]
    return styles, formats


def _moved_formula(value, col: int, origin_row: Optional[int], row_idx: int):
    """수식이면 원래 행 → 새 행으로 상대참조를 옮긴다. 수식이 아니면(수동 입력값) 그대로."""
    if isinstance(value, str) and value.startswith("=") and origin_row and origin_row != row_idx:
        letter = get_column_letter(col)
        return Translator(value, origin=f"{letter}{origin_row}").translate_formula(f"{letter}{row_idx}")
    return value


def _write_rows(ws, rows: list[list], *, new_from: int, small_flags: list[bool], styles, formats) -> int:
    """행들을 DB 표 자리에 쓰고, 마지막 행 번호를 돌려준다.

    기존 행(new_from 앞)은 값과 수식을 **있는 그대로** 둔다. 사람이 손으로 넣은 금액·최종요율·
    확정금액(예: `*0.7`, 0, 차액)을 표준 수식으로 되덮지 않는다. 행이 밀린 경우에만
    수식의 행 번호를 옮긴다. 표준 수식은 새로 추가하는 행에만 넣는다.
    """
    original_last = ws.max_row
    # 행이 당겨지거나 밀려도 서식은 그 행을 따라가야 하므로 먼저 떠 둔다.
    original = {
        r: [copy(ws.cell(row=r, column=c)._style) for c in range(1, LAST_COLUMN + 1)]
        for r in range(FIRST_DATA_ROW, original_last + 1)
    }
    for offset, values in enumerate(rows):
        row_idx = FIRST_DATA_ROW + offset
        is_new = offset >= new_from
        origin_row = values[ORIGIN_ROW] if len(values) > ORIGIN_ROW else None
        for col in range(1, LAST_COLUMN + 1):
            cell = ws.cell(row=row_idx, column=col)
            if styles is not None and is_new:
                cell._style = copy(styles[col - 1])
                cell.number_format = formats[col - 1]
            elif not is_new and origin_row in original:
                cell._style = copy(original[origin_row][col - 1])
            value = values[col - 1]
            cell.value = value if is_new else _moved_formula(value, col, origin_row, row_idx)
        if is_new:
            ws.cell(row=row_idx, column=11).value = AMOUNT_FORMULA
            ws.cell(row=row_idx, column=15).value = RATE_FORMULA.format(row=row_idx)
            ws.cell(row=row_idx, column=16).value = (
                0 if small_flags[offset] else FIXED_FORMULA.format(row=row_idx)
            )

    # 남은 행 지우기
    for row_idx in range(FIRST_DATA_ROW + len(rows), original_last + 1):
        for col in range(1, LAST_COLUMN + 1):
            ws.cell(row=row_idx, column=col).value = None

    return FIRST_DATA_ROW + len(rows) - 1


def _retarget_table(ws, new_last: int) -> str:
    """표(ListObject) 범위와 자동필터 범위를 새 범위로 맞춘다."""
    new_ref = f"A{FINAL_HEADER_ROW}:{get_column_letter(LAST_COLUMN)}{new_last}"
    table: Optional[Table] = (ws.tables or {}).get(FINAL_TABLE_NAME)
    if table is None:
        raise RuntimeError(f"'{ws.title}' 시트에 {FINAL_TABLE_NAME} 표가 없습니다.")
    table.ref = new_ref
    if table.autoFilter is not None:
        table.autoFilter.ref = new_ref
        # 남아 있던 필터 조건은 새 행을 숨길 수 있어 지운다.
        table.autoFilter.filterColumn = []
        table.autoFilter.sortState = None
    if getattr(table, "sortState", None) is not None:
        table.sortState = None
    ws.auto_filter.ref = None
    # 필터 조건만 지우면 필터가 숨겨 둔 행은 숨김으로 남는다.
    for row, dimension in list(ws.row_dimensions.items()):
        if row >= FIRST_DATA_ROW:
            dimension.hidden = False
    return new_ref


def _set_pivot_refresh(wb) -> None:
    for sheet in wb.worksheets:
        for pivot in getattr(sheet, "_pivots", []) or []:
            pivot.cache.refreshOnLoad = True


SLICER_TEMPLATE = DATA_DIR / "slicer_template.xlsx"


def _slicer_donor(source: Path, backup: Optional[Path]) -> Optional[Path]:
    """슬라이서를 가져올 파일. 슬라이서가 있는 파일을 만나면 템플릿으로 기억해 둔다.

    사용자가 고른 최종 엑셀에서 이미 슬라이서가 빠져 있어도(예: 한 번 잘못 저장된 파일)
    예전에 본 슬라이서 파일로 되살릴 수 있게 한다.
    """
    for candidate in (backup, source):
        if candidate and candidate.exists() and has_slicers(candidate):
            ensure_dirs()
            shutil.copy2(candidate, SLICER_TEMPLATE)
            return candidate
    return SLICER_TEMPLATE if SLICER_TEMPLATE.exists() else None


def _backup(path: Path) -> Optional[Path]:
    if not path.exists():
        return None
    ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = BACKUP_DIR / f"{path.stem}_{stamp}{path.suffix}"
    shutil.copy2(path, target)
    return target


def write_settlement(
    source_path: str | Path,
    result: ConversionResult,
    *,
    replace_month: bool = False,
    desktop_out_dir=None,
    vendor_name: str = "",
) -> WriteReport:
    """기존 최종 엑셀에 이번 달 행을 넣고, 바탕화면에 그 해 정산 파일을 만든다."""
    source_path = Path(source_path)
    target_month = result.settlement_month
    year = target_month.split("-")[0]

    backup_path = _backup(source_path)
    donor = _slicer_donor(source_path, backup_path)

    wb = openpyxl.load_workbook(source_path)
    try:
        ws = wb[FINAL_DETAIL_SHEET]
        styles, formats = _style_template(ws)

        existing = _read_rows(ws)
        kept, replaced = [], 0
        for values in existing:
            if replace_month and _month_text(values[2]).startswith(target_month):
                replaced += 1
                continue
            kept.append(values)

        new_values = [_row_values(r, vendor_name) for r in result.rows]
        all_values = kept + new_values
        small_flags = [False] * len(kept) + [r.소액처 for r in result.rows]

        new_last = _write_rows(
            ws, all_values, new_from=len(kept), small_flags=small_flags,
            styles=styles, formats=formats,
        )
        new_ref = _retarget_table(ws, new_last)

        if FINAL_SUMMARY_SHEET in wb.sheetnames:
            wb[FINAL_SUMMARY_SHEET][FINAL_SUMMARY_ISSUE_CELL] = round(result.확정금액합계, 2)
        _set_pivot_refresh(wb)
        wb.save(source_path)
    finally:
        wb.close()

    # openpyxl 은 슬라이서를 모르고 지운다. 저장 직전 백업에서 되돌린다.
    if donor:
        restore_slicers(donor, source_path)
    fit_slicers(source_path)

    desktop_path = _write_year_file(
        source_path, target_month, year, result, out_dir=desktop_out_dir
    )
    # 바탕화면 파일도 openpyxl 로 저장했으니 방금 고친 원본에서 다시 옮긴다.
    slicers = restore_slicers(source_path, desktop_path)
    fit_slicers(desktop_path)
    year_rows = sum(1 for v in all_values if _month_text(v[2]).startswith(year))

    return WriteReport(
        final_path=source_path,
        desktop_path=desktop_path,
        backup_path=backup_path,
        추가행수=len(result.rows),
        교체행수=replaced,
        금액합계=result.금액합계,
        확정금액합계=result.확정금액합계,
        소액처그룹=len(result.small_groups),
        소액처행수=sum(1 for r in result.rows if r.소액처),
        슬라이서=slicers,
        표범위=new_ref,
        총행수=len(all_values),
        연도행수=year_rows,
        연도=year,
    )


def _write_year_file(
    source_path: Path,
    settlement_month: str,
    year: str,
    result: ConversionResult,
    *,
    out_dir=None,
) -> Path:
    """방금 갱신한 최종 엑셀에서 그 해 정산분만 남겨 바탕화면에 저장한다."""
    target = build_output_path(settlement_month, out_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_path, target)

    wb = openpyxl.load_workbook(target)
    try:
        ws = wb[FINAL_DETAIL_SHEET]
        styles, formats = _style_template(ws)
        rows = [v for v in _read_rows(ws) if _month_text(v[2]).startswith(year)]
        # 전부 기존 행이므로(new_from=len) 값과 P 열을 그대로 옮기고 수식 행번호만 맞춘다.
        new_last = _write_rows(
            ws, rows, new_from=len(rows), small_flags=[False] * len(rows),
            styles=styles, formats=formats,
        )
        _retarget_table(ws, new_last)
        if FINAL_SUMMARY_SHEET in wb.sheetnames:
            wb[FINAL_SUMMARY_SHEET][FINAL_SUMMARY_ISSUE_CELL] = round(result.확정금액합계, 2)
        _set_pivot_refresh(wb)
        wb.save(target)
    finally:
        wb.close()
    return target
