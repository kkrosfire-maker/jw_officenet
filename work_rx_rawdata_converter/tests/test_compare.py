"""비교 규칙 시험 (가짜 처방 줄, 창·실제 자료 필요 없음).  python -X utf8 -m unittest discover -s tests -t ."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import capture
import compare
import managers
import reader
from compare import Entry
from reader import Line

MONTHS = [f"2026-{m:02d}" for m in range(5, 11)]      # 2026-05 ~ 2026-10
HOSPITAL = "111"


def lines(code, qtys, price=1000.0, product="가정10mg", maker="가제약", biz=HOSPITAL, hospital="가의원", pharma="", note=""):
    """MONTHS 의 뒤에서부터 qtys 를 채운다. 0 인 달은 줄이 없다."""
    return [Line(row=0, rx_month=m, input_month=compare.shift(m, 1), hospital=hospital, biz=biz, pharma=pharma or maker,
                 code=code, product=product, amount=price * q, price=price, qty_out=q, qty_in=0.0, maker=maker, note=note)
            for m, q in zip(MONTHS[-len(qtys):], qtys) if q]


def run(entries, data, month="2026-11", **kw):
    return compare.compare(entries, data, HOSPITAL, month, **kw)


def codes(items):
    return [i.code for i in items]


class CompareTest(unittest.TestCase):
    def test_totals_use_the_month_before(self):
        data = lines("640000001", [10, 20, 30]) + lines("640000002", [5], price=200.0)
        r = run([Entry("640000001", 50.0, 1000.0, 30.0)], data)
        self.assertEqual((r.total, r.base, r.base_total, r.count), (50000.0, "2026-10", 31000.0, 1))
        self.assertEqual(r.month_totals[-2:], [("2026-09", 20000.0, 1), ("2026-10", 31000.0, 2)])
        self.assertEqual(r.warnings, [])

    def test_new_items_say_whether_others_use_them_at_the_same_price(self):
        data = lines("640000001", [10]) + lines("640000002", [3], price=500.0, biz="222", hospital="나의원")
        r = run([Entry("640000002", 9.0, 500.0), Entry("640000009", 1.0, 70.0)], data)
        notes = {i.code: i.note for i in r.new_items}
        self.assertEqual(notes["640000002"], "다른 병원 1곳 사용 · 단가 일치")
        self.assertIn("쓴 곳이 없는 코드", notes["640000009"])
        self.assertEqual(r.new_items[1].maker, "가제약(코드로 추정)")    # 앞 4자리가 같은 코드의 제조사
        self.assertIn("(rawdata 에 없는 품목) [가제약(코드로 추정)]", compare.render(r))

    def test_over_past_maximum_only_when_strictly_greater(self):
        data = lines("640000001", [40, 25, 30]) + lines("640000002", [8, 12])
        r = run([Entry("640000001", 41.0, 1000.0), Entry("640000002", 12.0, 1000.0)], data)
        self.assertEqual(codes(r.over_max), ["640000001"])
        self.assertEqual(r.over_max[0].note, "과거 최대 40 (2026-08)")

    def test_missing_items_window_streak_and_alert(self):
        data = (lines("640000001", [200, 200, 200]) +            # 연속, 월 20만 → 알림
                lines("640000002", [10, 10, 10]) +               # 연속, 소액
                lines("640000003", [500, 0, 0, 0]) +             # 4개월 안(07)에 한 번
                lines("640000004", [500, 0, 0, 0, 0]) +          # 4개월보다 앞 → 안 나옴
                lines("640000005", [7]))
        r = run([Entry("640000005", 7.0, 1000.0)], data)
        self.assertEqual(codes(r.missing), ["640000001", "640000002", "640000003"])      # 알림 먼저, 다음은 평균 큰 순
        self.assertEqual([(m.streak, m.alert) for m in r.missing], [(True, True), (True, False), (False, False)])
        self.assertEqual(r.missing[0].average, 200000.0)
        self.assertEqual(r.missing[0].flow, (0, 0, 200, 200, 200))      # 달은 rawdata 에 있는 06~10월
        self.assertIn("!!가정10mg [가제약]", compare.render(r))

    def test_makers_are_grouped_even_when_the_settlement_name_changes(self):
        data = (lines("640000001", [10, 10], pharma="가제약-A")[:1] + lines("640000001", [10], pharma="가제약") +
                lines("650000001", [4], maker="나제약"))
        r = run([Entry("640000001", 30.0, 1000.0)], data)
        self.assertEqual(r.makers, [("가제약", 10000.0, 30000.0), ("나제약", 4000.0, 0.0)])

    def test_maker_months_and_items_under_each_maker(self):
        data = (lines("640000001", [10, 20, 30], product="가정10mg") + lines("640000002", [0, 5, 5], product="가정20mg") +
                lines("650000001", [4], maker="나제약", product="나정"))
        r = run([Entry("640000001", 50.0, 1000.0)], data)
        self.assertEqual(r.maker_months, ["2026-08", "2026-09", "2026-10"])
        self.assertEqual(r.maker_flow["가제약"], [10000.0, 25000.0, 35000.0])
        # 품목: [제품, 3개월 금액, 기준 달(10월) 금액, 이번 금액] — 증감(이번-기준) 절댓값 큰 순
        self.assertEqual(r.maker_items["가제약"], [["가정10mg", [10000, 20000, 30000], 30000, 50000],
                                                  ["가정20mg", [0, 5000, 5000], 5000, 0]])
        self.assertEqual(r.maker_items["나제약"], [["나정", [0, 0, 4000], 4000, 0]])

    def test_target_month_in_rawdata_is_not_history(self):
        data = lines("640000001", [10, 99])                       # 09월 10, 10월 99
        r = run([Entry("640000001", 20.0, 1000.0)], data, month="2026-10")
        self.assertEqual((r.base, r.base_total, codes(r.over_max)), ("2026-09", 10000.0, ["640000001"]))

    def test_differences_from_rawdata_are_reported(self):
        data = lines("640000001", [10])
        r = run([Entry("640000001", 10.0, 55.0, 9.0)], data)
        text = " ".join(r.warnings)
        self.assertIn("단가가 rawdata 와 다릅니다", text)
        self.assertIn("전월수량이 rawdata 와 다릅니다", text)

    def test_stale_rawdata_is_said_and_prev_qty_not_compared(self):
        r = run([Entry("640000001", 10.0, 1000.0, 999.0)], lines("640000001", [10]), month="2026-12")
        self.assertEqual(len(r.warnings), 1)
        self.assertIn("rawdata 가 2026-10 까지입니다", r.warnings[0])

    def test_unread_values(self):
        data = lines("640000001", [10]) + lines("640000002", [10])
        r = run([Entry("640000001", None, 1000.0), Entry("640000002", 3.0, None)], data)
        self.assertEqual(r.total, 3000.0)                         # 단가는 rawdata 것, 수량 모르면 제외
        self.assertEqual(r.missing, [])                           # 못 읽었어도 '빠진 품목'은 아니다
        self.assertEqual(len(r.warnings), 2)


class CodeCheckTest(unittest.TestCase):
    def data(self):
        return (lines("645400250", [165, 165, 142], product="제이정5/160밀리그램") +
                lines("645400230", [285, 285, 285], product="제이정10/160밀리그램") +
                lines("645400240", [240, 240, 240], product="제이정5/80밀리그램") +
                lines("645400999", [1, 1, 1], product="다른정5mg"))

    def test_split_rows_come_first_then_grown_quantity(self):
        r = run([Entry("645400240", 330.0, 1000.0, seqs=(127,)), Entry("645400230", 240.0, 1000.0, seqs=(126, 128)),
                 Entry("645400999", 9.0, 1000.0, seqs=(130, 140))], self.data())
        (check,) = r.code_checks
        self.assertEqual(check.missing.code, "645400250")
        self.assertEqual([i.code for i, _ in check.candidates], ["645400230", "645400240"])
        self.assertIn("떨어져 있음(순번 126, 128)", check.candidates[0][1][0])
        self.assertEqual(check.candidates[1][1], ["수량 늘어남 240 → 330"])

    def test_no_clue_no_check(self):
        r = run([Entry("645400240", 240.0, 1000.0, seqs=(1,)), Entry("645400230", 285.0, 1000.0, seqs=(2, 3))],
                self.data())
        self.assertEqual(r.code_checks, [])
        self.assertIn("645400250", codes(r.missing))

    def test_base_name(self):
        self.assertEqual(compare.base_name("제이포지정5/160밀리그램"), "제이포지정")
        self.assertEqual(compare.base_name("네일락정_(당귀·목과)"), "네일락정")


class IdentifyTest(unittest.TestCase):
    def data(self):
        return (lines("640000001", [7, 11], biz="111", hospital="한빛의원(김포)") +
                lines("640000001", [7, 22], biz="222", hospital="한빛의원(계양구)") +
                lines("640000002", [5, 6], biz="222", hospital="한빛의원(계양구)"))

    def test_same_names_are_told_apart_by_previous_quantity(self):
        entries = [Entry("640000001", 1.0, prev_qty=22.0), Entry("640000002", 1.0, prev_qty=6.0)]
        best = compare.sure(compare.identify(entries, self.data(), "2026-11"))
        self.assertEqual((best.biz, best.month, best.hits, best.total), ("222", "2026-11", 2, 2))

    def test_month_is_inferred_when_unknown(self):
        entries = [Entry("640000001", 1.0, prev_qty=11.0)]
        best = compare.sure(compare.identify(entries, self.data()))
        self.assertEqual((best.biz, best.month), ("111", "2026-11"))

    def test_ties_and_weak_matches_are_left_to_the_person(self):
        tie = compare.identify([Entry("640000001", 1.0, prev_qty=7.0)], self.data(), "2026-10")
        self.assertEqual(len(tie), 2)
        self.assertIsNone(compare.sure(tie))
        weak = [Entry("640000001", 1.0, prev_qty=22.0)] + [Entry(f"64000009{i}", 1.0, prev_qty=1.0) for i in range(3)]
        self.assertIsNone(compare.sure(compare.identify(weak, self.data(), "2026-11")))
        self.assertIsNone(compare.sure(compare.identify([Entry("640000001", 1.0, prev_qty=0.0)], self.data())))


class InputTest(unittest.TestCase):
    def merged(self, *rows):
        return capture.Merged([capture.Row(*r) for r in rows], {})

    def test_split_rows_are_summed_by_code(self):
        entries, lost = compare.from_capture(self.merged(
            (1, "640000001", 100.0, 9.0, 5.0, 1.0), (2, "640000002", 50.0, 0.0, None, 0.0),
            (3, "640000001", None, 9.0, 4.0, 0.0), (4, None, 1.0, 0.0, 1.0, 0.0)))
        self.assertEqual(entries, [Entry("640000001", 10.0, 100.0, 9.0, (1, 3)), Entry("640000002", None, 50.0, 0.0, (2,))])
        self.assertEqual(lost, [4])

    def test_from_lines(self):
        data = lines("640000001", [3, 4]) + lines("640000001", [1])
        self.assertEqual(compare.from_lines(data, HOSPITAL, "2026-10"), [Entry("640000001", 5.0, 1000.0)])


class ManagerTest(unittest.TestCase):
    def test_split_client_shows_settlement_by_item_manager(self):
        book = managers.ManagerBook(Path("x"), clients={HOSPITAL: ("가의원", "가의원")}, split_title="가의원",
                                    by_code={"640000001": "뉴", "640000002": "정"})
        data = lines("640000001", [10]) + lines("640000002", [20])
        r = run([Entry("640000001", 12.0, 1000.0), Entry("640000002", 15.0, 1000.0)], data, book=book)
        self.assertEqual(r.manager, "가의원")
        self.assertEqual(sorted(r.settle), [("뉴", 10000.0, 12000.0), ("정", 20000.0, 15000.0)])
        self.assertIn("<뉴>", compare.render(compare.compare([Entry("640000001", 99.0, 1000.0)], data, HOSPITAL,
                                                              "2026-11", book)))

    def test_unknown_client_is_reported(self):
        r = run([Entry("640000001", 1.0, 1000.0)], lines("640000001", [1]), book=managers.ManagerBook(Path("x")))
        self.assertIn(managers.NO_CLIENT, " ".join(r.warnings))


class ReaderFieldTest(unittest.TestCase):
    def test_maker_and_note_are_read_when_present(self):
        with tempfile.TemporaryDirectory() as d:
            wb = openpyxl.Workbook()
            wb.active.append(["처방월", "거래처", "사업자등록번호", "정산처", "보험코드", "제품", "금액", "제조사",
                              "처방전 비고", "처방전 상세 비고"])
            wb.active.append(["2026-10", "가의원", "1", "정산", "640000001", "약", 10, "제조", "이월", "다른 칸"])
            wb.save(Path(d) / "a.xlsx")
            (x,) = reader.read(Path(d) / "a.xlsx").lines
        self.assertEqual((x.maker, x.note, x.pharma), ("제조", "이월", "정산"))


if __name__ == "__main__":
    unittest.main()
