"""기준 데이터와 새 rawdata 비교·반영."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import baseline
import reader

HEADER = ["처방월", "정산월", "거래처", "사업자등록번호", "정산처", "보험코드", "제품", "수량(원외)", "금액", "수정자", "수정자"]


def row(month, hospital, code, qty, amount):
    return [month, "2026-12", hospital, "123-45-67890", "유니어스", code, "약" + code, qty, amount, "a", "b"]


class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def book(self, name, rows, header=HEADER):
        path = Path(self.tmp.name) / name
        wb = openpyxl.Workbook()
        wb.active.append(header)
        for r in rows:
            wb.active.append(r)
        wb.save(path)
        return path

    def test_added_changed_and_untouched(self):
        base = self.book("base.xlsx", [row("2026-10", "가의원", "A", 10, 100), row("2026-11", "가의원", "A", 5, 50),
                                       row("2026-11", "가의원", "B", 1, 10)])
        new = self.book("new.xlsx", [row("2026-11", "가의원", "A", 7, 70), row("2026-11", "가의원", "C", 2, 20)])
        diff = baseline.compare(base, new)
        self.assertEqual([(c.kind, c.code) for c in diff.changes], [("값 다름", "A"), ("새로 추가", "C")])
        self.assertEqual((diff.changes[0].before_amount, diff.changes[0].after_amount), (50, 70))
        self.assertEqual([c.code for c in diff.absent], ["B"])      # 지우지 않고 알리기만 한다

        out = Path(self.tmp.name) / "out.xlsx"
        baseline.merge(base, new, [c.key for c in diff.changes], out)
        got = sorted((x.rx_month, x.code, x.amount) for x in reader.read(out).lines)
        self.assertEqual(got, [("2026-10", "A", 100), ("2026-11", "A", 70), ("2026-11", "B", 10), ("2026-11", "C", 20)])

    def test_only_selected_and_reordered_columns(self):
        base = self.book("base.xlsx", [row("2026-11", "가의원", "A", 5, 50)])
        order = [8, 0, 1, 2, 3, 4, 5, 6, 7, 9, 10]
        new = self.book("new.xlsx", [[r[i] for i in order] for r in (row("2026-11", "가의원", "A", 7, 70), row("2026-11", "가의원", "C", 2, 20))],
                        [HEADER[i] for i in order])
        diff = baseline.compare(base, new)
        out = Path(self.tmp.name) / "out.xlsx"
        baseline.merge(base, new, [diff.changes[1].key], out)
        self.assertEqual(sorted((x.code, x.amount) for x in reader.read(out).lines), [("A", 50), ("C", 20)])
        values = list(openpyxl.load_workbook(out).active.values)
        self.assertEqual(list(values[0]), HEADER)
        self.assertEqual(values[2][-2:], ("a", "b"))

    def test_same_data_has_no_changes(self):
        base = self.book("base.xlsx", [row("2026-11", "가의원", "A", 5, 50), row("2026-11", "가의원", "A", 1, 10)])
        new = self.book("new.xlsx", [row("2026-11", "가의원", "A", 1, 10), row("2026-11", "가의원", "A", 5, 50)])
        self.assertEqual(baseline.compare(base, new).changes, [])


if __name__ == "__main__":
    unittest.main()
