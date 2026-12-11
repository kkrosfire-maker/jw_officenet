"""전체 통계 오류 확인·담당자 덧붙이기 시험.  python -m unittest discover -s tests -t ."""
import tempfile
import unittest
from pathlib import Path

import openpyxl

import managers
import total_check


def r(month, amount, manager="건스", hospital="가나의원", code="111111111", maker="제조", qty=None):
    return dict(month=month, rx=month, manager=manager, hospital=hospital, biz="", maker=maker,
                code=code, product="약" + chr(0xAC00 + int(code) % 11000), amount=amount, price=10.0,
                qty_out=amount / 10 if qty is None else qty, qty_in=0.0, status="등록")


MONTHS = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]


class CheckTest(unittest.TestCase):
    def test_swing_30_percent_and_stable(self):
        rows = [r(m, 1000) for m in MONTHS[:-1]] + [r("2026-12", 1300)]         # +30% → 급변
        rows += [r(m, 1000, manager="태사랑", hospital="다라") for m in MONTHS[:-1]] + [r("2026-12", 1299, manager="태사랑", hospital="다라")]
        res = total_check.check(rows)
        self.assertEqual([s.manager for s in res.swings], ["건스"])
        self.assertEqual(res.stable, 1)
        self.assertEqual(res.swings[0].drivers_hospital[0][0], "가나의원")

    def test_drop_and_new_manager(self):
        rows = [r(m, 1000) for m in MONTHS[:-1]] + [r("2026-12", 600, hospital="새곳", code="2")]
        rows += [r("2026-12", 500, manager="신규담당", hospital="새로")]
        by = {s.manager: s for s in total_check.check(rows).swings}
        self.assertIsNone(by["신규담당"].percent)
        self.assertAlmostEqual(by["건스"].percent, -0.4)

    def test_other_strength_is_not_alerted(self):
        def p(month, product, code, amount=200_000):
            return dict(r(month, amount, code=code), product=product, note="삭제" if month == "2026-11" else "")
        rows = [p(m, "도네필정10mg", "10") for m in MONTHS[:-1]]                  # 10mg 은 이번 달에 없음
        rows += [p("2026-12", "도네필정5mg", "5")]                              # 5mg 은 있음
        rows += [p(m, "파미클정250mg", "9") for m in MONTHS[:-1]]                # 다른 용량도 없음
        items = [i for i in total_check.check(rows).items if i.kind == "missing"]
        self.assertEqual([(i.code, i.other_strength, i.alert) for i in items], [("9", False, True), ("10", True, False)])
        self.assertEqual([s[0] for s in items[1].siblings], ["도네필정5mg"])
        self.assertEqual(items[1].remarks, [("2026-11", "삭제")])
        self.assertEqual(items[1].change, -200_000)

    def test_gone_hospital_needs_min_amount(self):
        keep = [r(m, 1000, hospital="그대로", code="9") for m in MONTHS]
        big = [r(m, 200_000, hospital="빠진곳", code="1") for m in MONTHS[1:-1]]
        small = [r(m, 5000, hospital="작은곳", code="3") for m in MONTHS[1:-1]]
        res = total_check.check(keep + big + small)
        self.assertEqual([(g.hospital, g.months, g.alert) for g in res.gone_hospitals], [("빠진곳", 4, True)])
        self.assertGreaterEqual(res.hidden, 1)

    def items(self, rows):
        res = total_check.check(rows)
        return {(f.kind, f.code): f for f in res.items}, res

    def test_missing_item_when_hospital_still_here(self):
        rows = [r(m, 1000, code="1") for m in MONTHS] + [r(m, 400_000, code="2") for m in MONTHS[2:-1]]
        got, res = self.items(rows)
        self.assertEqual(res.gone_hospitals, [])
        f = got[("missing", "2")]
        self.assertTrue(f.alert)                                  # 직전 3개월 연속
        self.assertEqual((f.before, f.after, f.manager), (40_000, 0.0, "건스"))

    def test_small_missing_item_is_hidden(self):
        rows = [r(m, 1000, code="1") for m in MONTHS] + [r(m, 30_000, code="2") for m in MONTHS[2:-1]]
        got, res = self.items(rows)
        self.assertNotIn(("missing", "2"), got)
        self.assertEqual(res.hidden, 1)

    def test_new_item(self):
        rows = [r(m, 1000, code="1") for m in MONTHS] + [r("2026-12", 300_000, code="7")]
        got, _ = self.items(rows)
        self.assertEqual(got[("new", "7")].after, 30_000)

    def test_up_down_30_percent_and_min_amount(self):
        base = [r(m, 400_000, code="1") for m in MONTHS[:-1]]
        rows = base + [r("2026-12", 520_000, code="1")]            # 수량 +30% → 급증
        rows += [r(m, 400_000, code="2") for m in MONTHS[:-1]] + [r("2026-12", 270_000, code="2")]       # -32.5% → 급감
        rows += [r(m, 400_000, code="3") for m in MONTHS[:-1]] + [r("2026-12", 300_000, code="3")]       # -25% → 아님
        rows += [r(m, 20_000, code="4") for m in MONTHS[:-1]] + [r("2026-12", 40_000, code="4")]         # 작음 → 숨김
        got, res = self.items(rows)
        self.assertEqual({k for k in got}, {("up", "1"), ("down", "2")})
        self.assertIn("과거 최대", got[("up", "1")].note)
        self.assertEqual(res.hidden, 1)

    def test_up_down_against_three_month_average(self):
        def series(code, *amounts):                      # 9·10·11월 → 12월
            return [r(m, v, code=code) for m, v in zip(MONTHS[2:], amounts)]
        rows = series("1", 400_000, 600_000, 400_000, 600_000)       # 늘었다 줄었다: 직전 범위 안 → 아님
        rows += series("2", 200_000, 200_000, 200_000, 290_000)      # +45% 지만 차이 9만원 → 숨김
        rows += series("3", 400_000, 500_000, 600_000, 900_000)      # 평균 50만 → 90만
        rows += series("4", 0, 500_000, 500_000, 900_000)[1:]        # 직전 3개월을 다 채우지 못함 → 판정 안 함
        got, res = self.items(rows)
        self.assertEqual({k for k in got if k[0] in ("up", "down")}, {("up", "3")})
        f = got[("up", "3")]
        self.assertEqual((f.before, f.after, f.change), (50_000, 90_000, 400_000))
        self.assertEqual(res.hidden, 1)

    def test_one_month_only(self):
        self.assertTrue(total_check.check([r("2026-12", 1)]).note)


class AddAssignmentsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "담당자_기준.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "거래처별 담당자"
        ws.append(["거래처, 사업자"])
        ws.append(["사업자번호", "거래처명", "담당자"])
        ws.append(["111-11-11111", "가나의원", "건스"])
        ws.append(["222-22-22222", "다라의원", None])
        ws2 = wb.create_sheet("윤병옥내과 품목")
        ws2.append(["품목담당 거래처", "보험코드", "제품", "담당자"])
        ws2.append(["윤병옥내과", "670603190", "약A", "정원유니어스"])
        wb.save(self.path)

    def rows(self, name):
        wb = openpyxl.load_workbook(self.path)
        out = [list(r) for r in wb[name].iter_rows(values_only=True)]
        wb.close()
        return out

    def test_new_client_empty_manager_cell_and_item(self):
        done = managers.add_assignments([
            dict(kind="client", biz="333-33-33333", name="새의원", manager="태사랑"),
            dict(kind="client", biz="222-22-22222", name="다라의원", manager="시토스"),
            dict(kind="client", biz="444-44-44444", name="빈칸", manager=""),
            dict(kind="item", code="123456789", product="약B", manager="뉴트리에스")], self.path)
        self.assertEqual(done, dict(clients=2, items=1))
        clients = self.rows("거래처별 담당자")
        self.assertEqual(clients[3], ["222-22-22222", "다라의원", "시토스"])
        self.assertEqual(clients[4], ["333-33-33333", "새의원", "태사랑"])
        self.assertEqual(len(clients), 5)
        self.assertEqual(self.rows("윤병옥내과 품목")[-1], ["윤병옥내과", "123456789", "약B", "뉴트리에스"])
        book = managers.load(self.path)
        self.assertEqual(book.clients["3333333333"], ("새의원", "태사랑"))
        self.assertEqual(book.by_code["123456789"], "뉴트리에스")
        self.assertTrue(list(self.path.parent.glob("담당자_기준_백업_*")))

    def test_existing_manager_is_not_overwritten(self):
        done = managers.add_assignments([dict(kind="client", biz="111-11-11111", name="가나의원", manager="다른사람")], self.path)
        self.assertEqual(done, dict(clients=0, items=0))
        self.assertEqual(self.rows("거래처별 담당자")[2][2], "건스")
        self.assertFalse(list(self.path.parent.glob("담당자_기준_백업_*")))

    def test_known_managers_excludes_split_title(self):
        book = managers.load(self.path)
        self.assertEqual(managers.known_managers(book), ["건스", "정원유니어스"])


if __name__ == "__main__":
    unittest.main()
