"""네오벤타 거래처는 담당자 기준 파일에서 읽는다."""
import openpyxl

from core import auto


def test_neoventa_clients_come_from_manager_master(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "거래처별 담당자"
    ws.append(["거래처, 사업자"])
    ws.append(["사업자번호", "거래처명", "담당자"])
    ws.append(["111-11-11111", "가나의원", "네오벤타(주)"])
    ws.append([2222222222, "다라의원", "건스"])
    ws.append(["333-33-33333", "마바의원", "네오벤타(주)"])
    path = tmp_path / "담당자_기준.xlsx"
    wb.save(path)

    in_raw = {"1111111111": "가나의원", "222-22-22222": "다라의원", "444-44-44444": "새의원"}
    mine, unknown = auto.split_clients(in_raw, path)
    assert mine == {"1111111111": "가나의원"}
    assert unknown == {"444-44-44444": "새의원"}
