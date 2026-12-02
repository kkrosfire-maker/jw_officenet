"""거래처명/담당자 엑셀 읽기. GUI와 무관하게 단독으로 사용·테스트할 수 있다.

두 가지 형식을 읽는다.
- 공통 기준 파일(담당자_기준.xlsx): `거래처별 담당자` 시트(머리글 이름으로 열을 찾는다) +
  사진 파일명에만 쓰는 이름을 모은 `사진분류 별칭` 시트.
- 그 밖의 엑셀: 첫 시트의 1열=거래처명, 2열=담당자 (예전 사진분류자료.xlsx 방식).
"""
import openpyxl

MASTER_SHEET = "거래처별 담당자"
ALIAS_SHEET = "사진분류 별칭"
NAME_HEADER = "거래처명"
MANAGER_HEADER = "담당자"


class ExcelParseError(Exception):
    pass


def _cell_text(value) -> str:
    return str(value).strip() if value else ""


def _is_master(wb) -> bool:
    return MASTER_SHEET in wb.sheetnames


def _find_header(rows, name_header=NAME_HEADER, manager_header=MANAGER_HEADER):
    """(머리글 줄 번호, 이름 열, 담당자 열). 머리글 이름으로 찾고, 못 찾으면 None."""
    for i, row in enumerate(rows):
        texts = [_cell_text(c) for c in row]
        if name_header in texts and manager_header in texts:
            return i, texts.index(name_header), texts.index(manager_header)
    return None


def _master_rows(wb) -> list[dict]:
    rows = list(wb[MASTER_SHEET].iter_rows(values_only=True))
    found = _find_header(rows)
    if not found:
        raise ExcelParseError(f"'{MASTER_SHEET}' 시트에서 '거래처명'·'담당자' 머리글을 찾지 못했습니다.")
    start, ni, mi = found
    out = []
    for row in rows[start + 1:]:
        name = _cell_text(row[ni]) if len(row) > ni else ""
        manager = _cell_text(row[mi]) if len(row) > mi else ""
        if name and manager:
            out.append({"거래처명": name, "담당자": manager})
    return out


def _alias_rows(wb) -> list[dict]:
    """사진 파일명에 쓰는 이름 (1열=이름, 2열=담당자, 제목·머리글 줄은 건너뛴다)."""
    if ALIAS_SHEET not in wb.sheetnames:
        return []
    rows = list(wb[ALIAS_SHEET].iter_rows(values_only=True))
    found = _find_header(rows, "사진에 쓰는 이름", MANAGER_HEADER)
    if not found:
        return []
    start, ni, mi = found
    out = []
    for row in rows[start + 1:]:
        name = _cell_text(row[ni]) if len(row) > ni else ""
        manager = _cell_text(row[mi]) if len(row) > mi else ""
        if name and manager:
            out.append({"거래처명": name, "담당자": manager})
    return out


def _dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for d in items:
        key = (d["거래처명"], d["담당자"])
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def parse_excel(filepath: str) -> list[dict]:
    """엑셀에서 거래처명/담당자 목록을 파싱해 반환.

    Raises:
        ExcelParseError: 빈 파일이거나 유효한 데이터 행이 없을 때
        Exception: openpyxl 읽기 실패
    """
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    try:
        if _is_master(wb):
            data = _dedupe(_master_rows(wb) + _alias_rows(wb))
            if not data:
                raise ExcelParseError("유효한 데이터가 없습니다.\n(거래처별 담당자 시트를 확인하세요)")
            return data
        rows = list(wb.active.iter_rows(values_only=True))
    finally:
        wb.close()

    if not rows:
        raise ExcelParseError("엑셀 파일이 비어 있습니다.")

    # 맨 위의 빈 줄은 건너뛰고, 첫 데이터 줄이 헤더인지 자동 감지
    start_row = next((i for i, r in enumerate(rows) if any(c not in (None, "") for c in r)), len(rows))
    if start_row < len(rows):
        first = [str(c).strip() if c else "" for c in rows[start_row]]
        if any(k in " ".join(first) for k in ["거래처", "담당자", "이름", "성명"]):
            start_row += 1

    data = []
    for row in rows[start_row:]:
        if len(row) < 2:
            continue
        name = str(row[0]).strip() if row[0] else ""
        manager = str(row[1]).strip() if row[1] else ""
        if name and manager:
            data.append({"거래처명": name, "담당자": manager})

    if not data:
        raise ExcelParseError("유효한 데이터가 없습니다.\n(거래처명, 담당자 열을 확인하세요)")

    return data


def add_entry(filepath: str, name: str, manager: str) -> None:
    """엑셀에 거래처명/담당자 한 줄을 추가해 저장한다. (.xlsx만 가능)

    기준 파일이면 `사진분류 별칭` 시트에 추가한다(사업자번호가 필요한 `거래처별 담당자` 는 직접 고친다)."""
    wb = openpyxl.load_workbook(filepath)
    try:
        if _is_master(wb):
            if ALIAS_SHEET not in wb.sheetnames:
                ws = wb.create_sheet(ALIAS_SHEET)
                ws.append(["사진분류 프로그램 — 사진 파일명에 쓰는 이름(거래처별 담당자 시트와 이름이 다른 것)", None])
                ws.append(["사진에 쓰는 이름", MANAGER_HEADER])
            wb[ALIAS_SHEET].append([name, manager])
        else:
            wb.active.append([name, manager])
        wb.save(filepath)
    finally:
        wb.close()


def _replace_in(ws, ni: int, mi: int, start: int, old_name, old_manager, name, manager) -> bool:
    for row in ws.iter_rows(min_row=start + 1):
        if _cell_text(row[ni].value) == old_name and _cell_text(row[mi].value) == old_manager:
            row[ni].value = name
            row[mi].value = manager
            return True
    return False


def update_entry(filepath: str, old_name: str, old_manager: str, name: str, manager: str) -> bool:
    """엑셀에서 (old_name, old_manager) 줄을 찾아 새 값으로 바꿔 저장한다. 못 찾으면 False."""
    wb = openpyxl.load_workbook(filepath)
    try:
        done = False
        if _is_master(wb):
            for sheet, headers in ((MASTER_SHEET, (NAME_HEADER, MANAGER_HEADER)),
                                   (ALIAS_SHEET, ("사진에 쓰는 이름", MANAGER_HEADER))):
                if sheet not in wb.sheetnames:
                    continue
                ws = wb[sheet]
                found = _find_header(list(ws.iter_rows(values_only=True)), *headers)
                if found:
                    start, ni, mi = found
                    if _replace_in(ws, ni, mi, start + 1, old_name, old_manager, name, manager):
                        done = True
                        break
        else:
            done = _replace_in(wb.active, 0, 1, 0, old_name, old_manager, name, manager)
        if done:
            wb.save(filepath)
        return done
    finally:
        wb.close()
