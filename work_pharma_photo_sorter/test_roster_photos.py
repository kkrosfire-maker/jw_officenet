import openpyxl
import pytest

import photos
import roster


def _xlsx(tmp_path, rows):
    p = tmp_path / "r.xlsx"
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(p)
    return str(p)


def test_parse_with_header(tmp_path):
    f = _xlsx(tmp_path, [("거래처명", "담당자"), ("A의원", "김"), ("B의원", None), (None, "이")])
    assert roster.parse_excel(f) == [{"거래처명": "A의원", "담당자": "김"}]


def test_parse_blank_rows_before_header(tmp_path):
    f = _xlsx(tmp_path, [(None, None), (None, None), ("거래처명", "담당자"), ("A의원", "김")])
    assert roster.parse_excel(f) == [{"거래처명": "A의원", "담당자": "김"}]


def test_parse_blank_rows_before_data_without_header(tmp_path):
    f = _xlsx(tmp_path, [(None, None), ("A의원", "김")])
    assert roster.parse_excel(f) == [{"거래처명": "A의원", "담당자": "김"}]


def test_parse_only_blank_rows(tmp_path):
    f = _xlsx(tmp_path, [(None, None), (None, None)])
    with pytest.raises(roster.ExcelParseError):
        roster.parse_excel(f)


def test_parse_without_header(tmp_path):
    f = _xlsx(tmp_path, [("A의원", "김")])
    assert roster.parse_excel(f) == [{"거래처명": "A의원", "담당자": "김"}]


def test_parse_no_valid_rows(tmp_path):
    f = _xlsx(tmp_path, [("거래처명", "담당자"), ("A의원", None)])
    with pytest.raises(roster.ExcelParseError):
        roster.parse_excel(f)


def test_list_images_filters_ext_and_dirs(tmp_path):
    for n in ["a.png", "b.JPG", "c.jfif", "d.txt", ".분류되돌리기.json"]:
        (tmp_path / n).write_text("x")
    (tmp_path / "sub.png").mkdir()
    assert sorted(photos.list_images(str(tmp_path))) == ["a.png", "b.JPG", "c.jfif"]


def _master(tmp_path):
    p = tmp_path / "m.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "거래처별 담당자"
    ws.append(["거래처, 사업자", None, None])
    ws.append(["사업자번호", "거래처명", "담당자"])
    ws.append(["111", "가의원(김포)", "갑"])
    ws.append(["222", "나의원", "을"])
    ws.append(["333", "나의원", "을"])          # 중복 줄
    al = wb.create_sheet("사진분류 별칭")
    al.append(["제목", None])
    al.append(["사진에 쓰는 이름", "담당자"])
    al.append(["가의원", "갑"])
    wb.save(p)
    return str(p)


def test_parse_master_reads_by_header_and_aliases(tmp_path):
    got = roster.parse_excel(_master(tmp_path))
    assert got == [{"거래처명": "가의원(김포)", "담당자": "갑"},
                   {"거래처명": "나의원", "담당자": "을"},
                   {"거래처명": "가의원", "담당자": "갑"}]


def test_master_add_goes_to_alias_sheet(tmp_path):
    f = _master(tmp_path)
    roster.add_entry(f, "다의원", "병")
    assert {"거래처명": "다의원", "담당자": "병"} in roster.parse_excel(f)
    wb = openpyxl.load_workbook(f)
    assert wb["거래처별 담당자"].max_row == 5            # 기준 시트는 그대로
    assert wb["사진분류 별칭"].max_row == 4


def test_master_update_in_master_and_alias(tmp_path):
    f = _master(tmp_path)
    assert roster.update_entry(f, "나의원", "을", "나의원", "정") is True
    assert roster.update_entry(f, "가의원", "갑", "가의원", "무") is True
    assert roster.update_entry(f, "없는의원", "갑", "x", "y") is False
    got = {(d["거래처명"], d["담당자"]) for d in roster.parse_excel(f)}
    assert ("나의원", "정") in got and ("가의원", "무") in got
