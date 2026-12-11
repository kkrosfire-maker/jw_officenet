"""필터를 지우면 필터가 숨겨 둔 행도 다시 보여야 한다."""
import openpyxl
from openpyxl.worksheet.table import Table

from core import writer
from core.config import FINAL_HEADER_ROW, FINAL_TABLE_NAME


def test_rows_hidden_by_old_filter_are_shown_again():
    wb = openpyxl.Workbook()
    ws = wb.active
    for col in range(1, 20):
        ws.cell(FINAL_HEADER_ROW, col, f"h{col}")
    ws.add_table(Table(displayName=FINAL_TABLE_NAME, ref=f"A{FINAL_HEADER_ROW}:S{FINAL_HEADER_ROW + 3}"))
    for row in range(FINAL_HEADER_ROW + 1, FINAL_HEADER_ROW + 3):
        ws.row_dimensions[row].hidden = True

    writer._retarget_table(ws, FINAL_HEADER_ROW + 3)

    assert not any(d.hidden for d in ws.row_dimensions.values())
