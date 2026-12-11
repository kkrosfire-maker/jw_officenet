"""처방내역의 새 달 탭은 앞달 탭의 양식을 따른다."""
import openpyxl
from openpyxl.styles import Alignment, Border, Side

from core import auto

HEAD = ["처방월", "정산월", "사업자등록번호", "제품"]


def test_new_month_tab_follows_previous_tab(tmp_path):
    box = Border(left=Side("thin"), right=Side("thin"), top=Side("thin"), bottom=Side("thin"))
    old = openpyxl.Workbook()
    ws = old.active
    ws.title = "9월"
    ws.append(HEAD)
    ws.append(["2026-09", "2026-10", "111", "약"])
    for row in ws.iter_rows():
        for cell in row:
            cell.border = box
    for cell in ws[2]:
        cell.alignment = Alignment(horizontal="left")
    ws["A2"].number_format = "@"
    ws.column_dimensions["D"].width = 30
    ws.row_dimensions[1].height = ws.row_dimensions[2].height = 27
    old.save(tmp_path / "old.xlsx")

    raw = openpyxl.Workbook()
    raw.active.append(["처방월", "정산월", "표시과목", "사업자등록번호", "제품"])      # 열이 하나 늘어난 원본
    for _ in range(2):
        raw.active.append(["2026-10", "2026-11", "내과", "111", "약"])
    raw.save(tmp_path / "raw.xlsx")

    path, _ = auto.build_history(tmp_path / "raw.xlsx", {"111": "가"}, tmp_path / "old.xlsx", tmp_path)
    new = openpyxl.load_workbook(path)["10월"]
    for cell in (new["A1"], new["C2"], new["E3"]):
        assert cell.border.left.style == "thin"
    assert new["A3"].number_format == "@"
    assert new["E3"].alignment.horizontal == "left"
    assert new.column_dimensions["E"].width == 30
    assert new.row_dimensions[3].height == 27
    assert new.freeze_panes is None
