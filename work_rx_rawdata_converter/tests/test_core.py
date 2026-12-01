"""읽기·담당자 연결·결과 시험 (가짜 엑셀, 창 필요 없음).  python -m unittest discover -s tests -t ."""
import datetime
import tempfile
import unittest
from pathlib import Path

import openpyxl

import managers
import reader
import result

HEAD = ["처방월", "정산월", "처방전상태", "거래처", "사업자등록번호", "정산처", "보험코드", "제품", "단가", "금액", "수정자", "수정자"]


def row(month="2026-10", hospital="가나의원", biz="111-11-11111", code="053601510", amount=1000, status="등록"):
    return [month, "2026-11", status, hospital, biz, "제약   ", code, "약", 10, amount, None, None]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def book(self, name, rows, sheet="Sheet1"):
        wb = openpyxl.Workbook()
        wb.active.title = sheet
        for r in rows:
            wb.active.append(r)
        wb.save(self.dir / name)
        return self.dir / name

    def master(self, extra=()):
        wb = openpyxl.Workbook()
        wb.active.title = managers.SHEET
        for r in [list(managers.CLIENT_COLUMNS),
                  ["111-11-11111", "가나의원", "가담당"],
                  ["222-22-22222", "분할의원", "분할의원"],
                  ["333-33-33333", "빈담당의원", None],
                  *extra]:
            wb.active.append(r)
        items = wb.create_sheet("분할의원" + managers.ITEM_SUFFIX)
        for r in [list(managers.ITEM_COLUMNS),
                  ["분할의원", "SB0360937", "구세정", "갑담당"],
                  ["분할의원", 670606170, "올로프리정", "갑담당"],
                  ["분할의원", "670606170", "올로프리정", "을담당"]]:
            items.append(r)
        wb.save(self.dir / "담당자_기준.xlsx")
        return self.dir / "담당자_기준.xlsx"


class ReaderTest(Base):
    def test_reads_by_header_name_in_any_order(self):
        order = list(reversed(range(len(HEAD))))
        rows = [[HEAD[i] for i in order], [row(code=53601510)[i] for i in order]]
        line, = reader.read(self.book("r.xlsx", [["제목"], *rows])).lines
        self.assertEqual((line.rx_month, line.biz, line.code, line.pharma, line.amount, line.row),
                         ("2026-10", "1111111111", "053601510", "제약", 1000.0, 3))

    def test_missing_required_column_is_not_guessed(self):
        head = ["청구금액" if h == "금액" else h for h in HEAD]
        path = self.book("r.xlsx", [head, row()])
        with self.assertRaises(reader.MissingColumns) as e:
            reader.read(path)
        self.assertEqual(e.exception.missing, ["금액"])
        self.assertEqual(reader.read(path, {"금액": "청구금액"}).lines[0].amount, 1000.0)

    def test_duplicate_required_header_is_rejected(self):
        with self.assertRaises(reader.MissingColumns) as e:
            reader.read(self.book("r.xlsx", [HEAD + ["금액"], row() + [1]]))
        self.assertEqual(e.exception.ambiguous, ["금액"])

    def test_unreadable_rows_are_reported_not_dropped_silently(self):
        total = [None] * 9 + [5000, None, None]
        data = reader.read(self.book("r.xlsx", [HEAD, row(), [None] * 12, total, row(amount="1,200")]))
        self.assertEqual([x.amount for x in data.lines], [1000.0, 1200.0])
        self.assertEqual([n for n, _ in data.problems], [4])

    def test_month_forms(self):
        for v in ("2026-10", "202610", "2026년 10월", "2026.10", "2026-10-01", datetime.datetime(2026, 10, 1)):
            self.assertEqual(reader.month_text(v), "2026-10", v)
        for v in ("10월", "2026-13", None):
            self.assertEqual(reader.month_text(v), "", v)

    def test_source_file_is_untouched(self):
        path = self.book("r.xlsx", [HEAD, row()])
        before = path.read_bytes()
        reader.read(path)
        self.assertEqual(path.read_bytes(), before)


class ManagerTest(Base):
    def linked(self, *rows, extra=()):
        data = reader.read(self.book("r.xlsx", [HEAD, *rows]))
        book = managers.load(self.master(extra=extra))
        return data, book, managers.link(data.lines, book)

    def test_client_by_business_number(self):
        _, _, (k,) = self.linked(row(hospital="가나의원(부산)"))
        self.assertEqual((k.manager, k.settle_manager, k.issue), ("가담당", "가담당", ""))

    def test_split_clinic_uses_code_table_and_upper_row(self):
        yb = dict(hospital="분할의원", biz="222-22-22222")
        _, _, got = self.linked(row(code="SB0360937", **yb), row(code="670606170", **yb), row(code="999999999", **yb))
        self.assertEqual([(k.manager, k.settle_manager) for k in got],
                         [("분할의원", "갑담당"), ("분할의원", "갑담당"), ("분할의원", "")])
        self.assertEqual([k.issue for k in got], ["", "", managers.NO_ITEM])

    def test_unknown_and_blank_clients_are_flagged(self):
        data, book, got = self.linked(row(biz="999-99-99999"), row(biz="333-33-33333"))
        self.assertEqual([k.issue for k in got], [managers.NO_CLIENT, managers.NO_MANAGER])
        self.assertEqual(len(result.checks(data, got, book)), 2)

    def test_rows_far_below_are_read_and_conflicts_reported(self):
        extra = [[None]] * 100 + [["444-44-44444", "신규의원", "나담당"], ["111-11-11111", "가나의원", "다담당"]]
        data, book, got = self.linked(row(biz="444-44-44444"), row(), extra=extra)
        self.assertEqual([k.manager for k in got], ["나담당", "가담당"])
        self.assertEqual(book.conflicts, [("1111111111", "가나의원", "가담당", "다담당")])

    def test_missing_item_sheet_is_rejected(self):
        path = self.book("m.xlsx", [list(managers.CLIENT_COLUMNS)], managers.SHEET)
        with self.assertRaises(ValueError):
            managers.load(path)


class ResultTest(Base):
    def test_summary_and_file(self):
        data = reader.read(self.book("r.xlsx", [HEAD, row("2026-09", amount=100), row(amount=200.5), row(status="반려")]))
        book = managers.load(self.master())
        linked = managers.link(data.lines, book)
        self.assertEqual(result.monthly(linked), [("2026-09", 1, 1, 100.0), ("2026-10", 1, 2, 1200.5)])
        today = datetime.date(2026, 11, 30)
        out = result.write(result.free_path(self.dir, today), data, linked, book)
        self.assertEqual(out.name, "처방정리_(261130).xlsx")
        self.assertEqual(result.free_path(self.dir, today).name, "처방정리_(261130b).xlsx")
        with self.assertRaises(FileExistsError):
            result.write(out, data, linked, book)
        wb = openpyxl.load_workbook(out)
        self.assertEqual(wb.sheetnames, ["요약", "확인필요", "정리"])
        self.assertEqual(wb["정리"].max_row, 4)
        self.assertEqual(wb["정리"]["H2"].value, "053601510")
        self.assertEqual(wb["확인필요"]["B2"].value, "반려")


if __name__ == "__main__":
    unittest.main()
