"""상태(입력완료·통계없음·정산불가·통계이월)의 의미와 이월 — 사진 프로그램과 정산 알림이 함께 쓰는 장부 규칙."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ledger

HEAD = ["연도", "담당자명", "상태", "거래처명", "처방월", "입력월", "제약사명", "통합", None, "특이사항"]


def line(pharma, status=None, rx="10월", im="11월", year=2026, hospital="A의원", note=None, mark=None):
    return [year, "담당A", status, hospital, rx, im, pharma, None, mark, note]


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def book(self, name, rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = ledger.SHEET
        ws.append(HEAD)
        for r in rows:
            ws.append(r)
        p = self.dir / name
        wb.save(p)
        return str(p)

    def rows(self, path, *cols):
        wb = openpyxl.load_workbook(path)
        out = [tuple(r[c] for c in cols) for r in wb[ledger.SHEET].iter_rows(min_row=2, values_only=True) if r[3]]
        wb.close()
        return out


class MergeStatusTest(Case):
    def test_no_stats_and_carried_reach_base_once(self):
        base = self.book("base.xlsx", [line("가제약"), line("나제약")])
        work = self.book("w.xlsx", [line("가제약", "통계없음"), line("나제약", "통계이월"), line("다제약", "통계없음")])
        self.assertEqual(ledger.merge_into_base(work, base), (2, 1))
        self.assertEqual(self.rows(base, 6, 2), [("가제약", "통계없음"), ("나제약", "통계이월"), ("다제약", "통계없음")])
        self.assertEqual(ledger.merge_into_base(work, base), (0, 0))

    def test_provisional_status_is_updated_when_data_arrives_later(self):
        base = self.book("base.xlsx", [line("가제약", "통계없음"), line("나제약", "통계이월")])
        work = self.book("w.xlsx", [line("가제약", "입력완료"), line("나제약", "정산불가")])
        self.assertEqual(ledger.merge_into_base(work, base), (2, 0))
        self.assertEqual(self.rows(base, 2), [("입력완료",), ("정산불가",)])
        self.assertEqual(ledger.merge_into_base(work, base), (0, 0))

    def test_finished_status_is_never_downgraded(self):
        base = self.book("base.xlsx", [line("가제약", "입력완료")])
        work = self.book("w.xlsx", [line("가제약", "통계없음")])
        self.assertEqual(ledger.merge_into_base(work, base), (0, 0))
        self.assertEqual(self.rows(base, 2), [("입력완료",)])

    def test_carried_case_finished_next_month_is_its_own_row(self):
        base = self.book("base.xlsx", [line("가제약", "통계이월")])
        work = self.book("w.xlsx", [line("가제약", "입력완료", rx="10월", im="12월")])
        self.assertEqual(ledger.merge_into_base(work, base), (0, 1))
        self.assertEqual(self.rows(base, 4, 5, 2), [("10월", "11월", "통계이월"), ("10월", "12월", "입력완료")])
        self.assertEqual(ledger.merge_into_base(work, base), (0, 0))


class NewMonthTest(Case):
    def make(self, rows, month="12월"):
        prev = self.book("prev.xlsx", rows)
        new = str(self.dir / "new.xlsx")
        n = ledger.create_work_file(prev, new, month)
        out = self.rows(new, 6, 4, 5, 2)
        self.assertEqual(n, len(out))
        return new, out

    def test_carried_row_adds_a_pending_row_with_original_month(self):
        new, out = self.make([line("가제약", "통계이월", note="10월 통계 다음달로 이월", mark=1), line("나제약", "입력완료")])
        self.assertEqual(out, [("가제약", "11월", "12월", None), ("가제약", "10월", "12월", None),
                               ("나제약", "11월", "12월", None)])
        self.assertEqual(self.rows(new, 8, 9)[1], (None, "10월 통계 다음달로 이월"))
        wb = openpyxl.load_workbook(new)
        self.assertEqual(wb[ledger.SHEET]["H3"].value, None)             # 통합 열이 비어 있던 원본은 그대로

    def test_late_row_that_was_handled_is_not_copied(self):
        _, out = self.make([line("가제약", "입력완료", rx="9월"), line("가제약", "통계없음", rx="9월"),
                            line("가제약", "정산불가", rx="9월"), line("가제약", "입력완료")])
        self.assertEqual(out, [("가제약", "11월", "12월", None)])

    def test_unfinished_or_carried_late_row_stays_with_its_month(self):
        _, out = self.make([line("가제약", None, rx="9월"), line("나제약", "통계이월", rx="9월")])
        self.assertEqual(out, [("가제약", "9월", "12월", None), ("나제약", "9월", "12월", None)])

    def test_carried_row_across_year(self):
        new, out = self.make([line("가제약", "통계이월", rx="11월", im="12월")], "1월")
        self.assertEqual(out, [("가제약", "12월", "1월", None), ("가제약", "11월", "1월", None)])
        self.assertEqual(self.rows(new, 0), [(2027,), (2027,)])

    def test_rows_already_made_for_the_month_still_get_carried_rows(self):
        src = [line("가제약", "통계이월"), line("나제약", "입력완료"), line("나제약", None, rx="11월", im="12월")]
        _, out = self.make(src)
        self.assertEqual(out, [("나제약", "11월", "12월", None), ("가제약", "10월", "12월", None)])


class MarkDoneStatusTest(Case):
    def test_empty_row_is_filled_before_no_stats_row(self):
        p = self.book("w.xlsx", [line("가제약", "통계없음"), line("가제약")])
        self.assertEqual(ledger.mark_done(p, "A의원", "10월", 2026, "가제약", "11월"), ("updated", 3))

    def test_late_arrival_overwrites_no_stats_or_carried(self):
        p = self.book("w.xlsx", [line("가제약", "통계이월"), line("나제약", "정산불가")])
        self.assertEqual(ledger.mark_done(p, "A의원", "10월", 2026, "가제약", "11월"), ("updated", 2))
        self.assertEqual(ledger.mark_done(p, "A의원", "10월", 2026, "나제약", "11월")[0], "added")

    def test_december_rx_row_written_with_input_year_is_found_in_january(self):
        p = self.book("w.xlsx", [line("가제약", rx="12월", im="1월", year=2027)])
        self.assertEqual(ledger.mark_done(p, "A의원", "12월", 2026, "가제약", "1월"), ("updated", 2))
        self.assertEqual(ledger.MasterExcel(p).pharmas_for("A의원", "12월", 2026), ["가제약"])


class ReadAndSetStatusTest(Case):
    def test_read_month_rows(self):
        p = self.book("w.xlsx", [line("가제약 (2)", "통계없음"), line("나제약", im="12월"), line("다제약")])
        got = ledger.read_month_rows(p, 11)
        self.assertEqual([(r.pharma, r.status, r.done) for r in got], [("가제약", "통계없음", True), ("다제약", "", False)])

    def test_set_status_writes_note_only_for_carried(self):
        p = self.book("w.xlsx", [line("가제약", note="메모"), line("나제약")])
        self.assertEqual(ledger.set_status(p, 11, "담당A", "A의원", "가제약", ledger.CARRIED), 1)
        self.assertEqual(ledger.set_status(p, 11, "담당A", "A의원", "나제약", ledger.NOSTATS), 1)
        self.assertEqual(self.rows(p, 2, 8, 9), [("통계이월", 1, "메모 / 10월 통계 다음달로 이월"), ("통계없음", 1, None)])
        self.assertEqual(ledger.set_status(p, 11, "담당A", "A의원", "가제약", ledger.CARRIED), 0)

    def test_set_status_touches_only_matching_unfinished_rows(self):
        other = line("가제약")
        other[1] = "담당B"
        p = self.book("w.xlsx", [line("(주)가제약"), line("가제약", "입력완료"), other, line("가제약", rx="9월", im="12월")])
        self.assertEqual(ledger.set_status(p, 11, "담당A", "A의원", "가제약", ledger.NOSTATS), 1)
        self.assertEqual(self.rows(p, 2), [("통계없음",), ("입력완료",), (None,), (None,)])
        before = Path(p).read_bytes()
        self.assertEqual(ledger.set_status(p, 11, "담당A", "없는의원", "가제약", ledger.NOSTATS), 0)
        self.assertEqual(Path(p).read_bytes(), before)                    # 바꿀 줄이 없으면 파일을 건드리지 않는다

    def test_carry_note_month_and_no_duplicate(self):
        self.assertEqual(ledger.carry_note("", "08월", "11월"), "8월 통계 다음달로 이월")
        self.assertEqual(ledger.carry_note(None, "", "1월"), "12월 통계 다음달로 이월")
        self.assertEqual(ledger.carry_note("10월 통계 다음달로 이월", "10월", "11월"), "10월 통계 다음달로 이월")


if __name__ == "__main__":
    unittest.main()
