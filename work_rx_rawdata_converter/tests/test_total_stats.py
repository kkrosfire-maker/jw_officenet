"""전체 통계 시험 — 영업담당자 바꾸기·시트 이름·못 찾은 거래처 (엑셀 프로그램 없이, prepare 까지).  python -m unittest discover -s tests -t ."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import managers
import reader
import total_stats

HEAD = ["처방월", "정산월", "처방전상태", "거래처", "사업자등록번호", "영업담당자", "정산처", "보험코드", "제품", "금액"]


def line(biz, month="2026-11", settle="2026-12", amount=1000, code="053601510", name="가나의원"):
    return [month, settle, "등록", name, biz, "정원유니어스", "제약", code, "약", amount]


class PrepareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.book = managers.ManagerBook(self.dir / "m.xlsx")
        self.book.clients = {"1111111111": ("가나의원", "건스"), "2222222222": ("다라의원", ""),
                             "3333333333": ("윤병옥내과의원", "윤병옥내과")}
        self.book.split_title = "윤병옥내과"
        self.book.by_code = {"053601510": "뉴트리에스"}

    def raw(self, rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(HEAD)
        for r in rows:
            ws.append(r)
        path = self.dir / "raw.xlsx"
        wb.save(path)
        return path

    def test_manager_replaced_and_sheet_name(self):
        p = total_stats.prepare(self.raw([line("111-11-11111"), line("111-11-11111", settle="2026-11")]), self.book)
        col = p.header.index("영업담당자")
        self.assertEqual([r[col] for r in p.rows], ["건스", "건스"])
        self.assertEqual(p.sheet_name, "26.12")
        self.assertEqual(p.unmatched, [])

    def test_split_hospital_uses_item_manager(self):
        p = total_stats.prepare(self.raw([line("333-33-33333")]), self.book)
        self.assertEqual(p.rows[0][p.header.index("영업담당자")], "뉴트리에스")

    def test_unmatched_are_blank_and_listed(self):
        p = total_stats.prepare(self.raw([line("999-99-99999", amount=500, name="새의원"),
                                          line("999-99-99999", amount=700, name="새의원"),
                                          line("222-22-22222")]), self.book)
        col = p.header.index("영업담당자")
        self.assertEqual([r[col] for r in p.rows], [None, None, None])
        first = p.unmatched[0]
        self.assertEqual((first.hospital, first.count, first.amount, first.biz, first.kind), ("새의원", 2, 1200, "999-99-99999", "client"))
        self.assertIn(managers.NO_CLIENT, [m.why for m in p.unmatched])
        self.assertIn(managers.NO_MANAGER, [m.why for m in p.unmatched])

    def test_item_without_manager_is_listed_by_code(self):
        p = total_stats.prepare(self.raw([line("333-33-33333", code="111111111"), line("333-33-33333", code="111111111"),
                                          line("333-33-33333", code="222222222")]), self.book)
        items = [m for m in p.unmatched if m.kind == "item"]
        self.assertEqual(sorted((m.code, m.count) for m in items), [("111111111", 2), ("222222222", 1)])
        self.assertTrue(all(m.why == managers.NO_ITEM for m in items))

    def test_sheet_name_without_input_month_is_next_month(self):
        rows = [line("111-11-11111", settle=None, month="2026-12")]
        self.assertEqual(total_stats.prepare(self.raw(rows), self.book).sheet_name, "27.01")

    def test_missing_manager_column(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append([h for h in HEAD if h != "영업담당자"])
        ws.append(["2026-11", "2026-12", "등록", "가나의원", "111-11-11111", "제약", "053601510", "약", 1000])
        path = self.dir / "raw2.xlsx"
        wb.save(path)
        with self.assertRaises(total_stats.TotalStatsError):
            total_stats.prepare(path, self.book)

    def test_sheet_keeps_latest_four_settle_months(self):
        rows = [line("111-11-11111", month=f"2026-{m - 1:02d}", settle=f"2026-{m:02d}") for m in range(7, 13)]
        path = self.raw(rows)
        got = total_stats.prepare(path, self.book)
        col = got.header.index("정산월")
        self.assertEqual([r[col] for r in got.rows], ["2026-09", "2026-10", "2026-11", "2026-12"])
        self.assertEqual(len(total_stats.prepare(path, self.book, months=None).rows), 6)


if __name__ == "__main__":
    unittest.main()
