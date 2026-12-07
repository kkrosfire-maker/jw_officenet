import datetime as dt
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app, core, deadline_ocr, schedule, store
from shared import ledger, names
Row = ledger.Row


def rows():
    return [Row("건스", "A의원", "(주)이든파마", ""), Row("건스", "A의원", "(주)이든파마", "입력완료"),
            Row("태사랑", "B내과", "맥널티제약(주)", "입력완료"), Row("태사랑", "B내과", "삼익제약", ""),
            Row("태사랑", "C내과", "대한뉴팜(주)", "")]


class CoreTest(unittest.TestCase):
    def view(self, dls, rules=None):
        return core.build_view(2026, 11, dls, rows(), rules, dt.date(2026, 11, 10))

    def test_same_hospital_pharma_lines_merge_and_partial_is_pending(self):
        v = self.view([schedule.Deadline(10, "이든파마", 11)])
        (i,) = v["items"]
        self.assertEqual((i["total"], i["done_n"], i["done"]), (2, 1, False))

    def test_alias_links_different_name(self):
        v = self.view([schedule.Deadline(12, "한국맥널티")], schedule.Rules(alias=[("한국맥널티", "맥널티제약(주)")]))
        self.assertEqual(v["items"][0]["pharma"], "맥널티제약(주)")
        self.assertTrue(v["items"][0]["done"])

    def test_unlinked_and_missing_and_notice(self):
        v = self.view([schedule.Deadline(5, "동성제약"), schedule.Deadline(11, "코드등록도 마감", None, True)])
        self.assertEqual([u["name"] for u in v["unlinked"]], ["동성제약"])
        self.assertEqual(len(v["notices"]), 1)
        self.assertIn("삼익제약", [m["pharma"] for m in v["missing"]])      # 마감일 못 찾은 제약사

    def test_ignored_missing_is_flagged(self):
        dls = [schedule.Deadline(5, "동성제약")]
        v = core.build_view(2026, 11, dls, rows(), None, dt.date(2026, 11, 10), {names.norm("(주)삼익제약")})
        self.assertEqual([m["pharma"] for m in v["missing"] if m["ignored"]], ["삼익제약"])
        self.assertTrue(any(not m["ignored"] for m in v["missing"]))

    def test_summary_overdue_and_today(self):
        v = self.view([schedule.Deadline(6, "삼익제약"), schedule.Deadline(10, "대한뉴팜"), schedule.Deadline(13, "이든파마")])
        s = v["summary"]
        self.assertEqual((s["overdue"], s["today"], s["pending"], s["done"]), (1, 1, 3, 0))

    def test_ocr_typo_is_fixed_but_other_names_not_merged(self):
        book = names.NameBook.from_names(["(주)팜젠사이언스", "파마사이언스코리아(주)"])
        self.assertEqual(schedule.resolve("팡젠사이언스", book)[1], "fixed")
        self.assertEqual(schedule.resolve("한국파마", book)[0], None)

    def test_last_day_is_latest_deadline_including_notice(self):
        v = self.view([schedule.Deadline(5, "삼익제약"), schedule.Deadline(13, "코드등록도 마감", None, True)])
        self.assertEqual(v["last_day"], 13)
        self.assertIsNone(self.view([])["last_day"])

    def test_without_work_rows_sheet_shows_deadlines(self):
        dls = [schedule.Deadline(5, "삼익제약", 11), schedule.Deadline(5, "삼익제약", 11), schedule.Deadline(6, "동성제약"),
               schedule.Deadline(11, "코드등록도 마감", None, True)]
        v = core.build_view(2026, 11, dls, [], None, dt.date(2026, 11, 10))
        self.assertEqual([(e["day"], e["name"], e["hour"]) for e in v["sheet"]], [(5, "삼익제약", 11), (6, "동성제약", None)])
        self.assertEqual((v["items"], v["unlinked"], v["missing"]), ([], [], []))
        self.assertEqual(self.view(dls)["sheet"], [])                      # 엑셀 줄이 있으면 쓰지 않는다

    def test_assign_days_skips_other_month_and_fills_unread(self):
        read = {(0, c): n for c, n in enumerate([29, 30, 1, 2, 3, 4, 5])}
        read.update({(1, c): n for c, n in enumerate([6, 7, 8, 0, 10, 11, 12])})
        days = deadline_ocr.assign_days(read, 31)
        self.assertNotIn((0, 1), days)                                     # 지난달 30일
        self.assertEqual((days[(0, 2)], days[(1, 3)]), (1, 9))             # 못 읽은 9일도 살아남는다

    def test_follower_takes_leader_deadline(self):
        light = Row("정원", "D의원", "(주)라이트팜텍", "")
        rules = schedule.Rules.start()
        dls = [schedule.Deadline(8, "에스디파마")]
        for extra in ([], [Row("정원", "E의원", "에스디파마", "")]):          # 에스디파마 거래가 없는 달에도 따라간다
            v = core.build_view(2026, 12, dls, [light] + extra, rules, dt.date(2026, 11, 30))
            got = sorted((i["day"], i["hospital"], i["how"]) for i in v["items"])
            self.assertEqual(got, [(8, "D의원", "follow")] + ([(8, "E의원", "ok")] if extra else []))
            self.assertEqual((v["missing"], v["unlinked"]), ([], []))
        own = core.build_view(2026, 12, dls + [schedule.Deadline(10, "라이트팜텍")], [light], rules, dt.date(2026, 11, 30))
        self.assertEqual([i["day"] for i in own["items"]], [10])                # 마감표에 직접 적히면 그 날짜

    def test_fix_rule_applies_to_stored_name_and_not_to_similar_one(self):
        kips = Row("정원", "D의원", "킵스바이오파마", "")
        rules = schedule.Rules.start()
        dls = [schedule.Deadline(4, "킴스바이오파마"), schedule.Deadline(5, "킴스제약")]
        v = core.build_view(2026, 12, dls, [kips], rules, dt.date(2026, 11, 30))
        self.assertEqual([(i["day"], i["pharma"], i["how"], i["raw"]) for i in v["items"]],
                         [(4, "킵스바이오파마", "fixed", "킴스바이오파마")])
        self.assertEqual([u["name"] for u in v["unlinked"]], ["킴스제약"])
        shown = core.build_view(2026, 12, dls, [], rules, dt.date(2026, 11, 30))["sheet"]       # 엑셀이 없어도 고쳐 보인다
        self.assertEqual([e["name"] for e in shown], ["킵스바이오파마", "킴스제약"])

    def test_no_trade_rule_hides_name_and_follow_rule_is_removable(self):
        v = self.view([schedule.Deadline(5, "동성제약")], schedule.Rules(alias=[("동성제약", "-")]))
        self.assertEqual(v["unlinked"], [])
        rules = schedule.Rules.start()
        rules.remove("follow", "(주)라이트팜텍")
        light = Row("정원", "D의원", "(주)라이트팜텍", "")
        v = core.build_view(2026, 12, [schedule.Deadline(8, "에스디파마")], [light], rules, dt.date(2026, 11, 30))
        self.assertEqual(v["items"], [])

    def test_rule_set_validates_and_replaces(self):
        rules = schedule.Rules()
        rules.set("alias", "한국맥널티", "맥널티제약(주)")
        rules.set("alias", "(주)한국맥널티", "-")
        self.assertEqual(rules.alias, [("(주)한국맥널티", "-")])
        for bad in (("alias", "", "x"), ("fix", "가", "-"), ("follow", "(주)가나", "가나"), ("없음", "a", "b")):
            with self.assertRaises(ValueError):
                rules.set(*bad)

    def test_rules_are_migrated_saved_and_kept(self):
        with tempfile.TemporaryDirectory() as d:
            os.environ["SETTLEMENT_CHECKER_DIR"] = d
            try:
                with open(os.path.join(d, "aliases.json"), "w", encoding="utf-8") as f:
                    f.write('{"한국맥널티": "맥널티제약(주)"}')
                self.assertEqual(store.load_rules().get("alias", "한국맥널티"), "맥널티제약(주)")
                self.assertFalse(os.path.exists(os.path.join(d, "rules.json")))             # 읽기만으로는 만들지 않는다
                api = app.Api()
                self.assertTrue(api.add_rule("fix", "대한뉴펌", "대한뉴팜")["ok"])
                self.assertFalse(api.add_rule("fix", "", "x")["ok"])
                api.remove_rule("follow", "라이트팜텍")
                r = store.load_rules()
                self.assertEqual((r.get("fix", "대한뉴펌"), r.follow, r.get("alias", "한국맥널티")),
                                 ("대한뉴팜", [], "맥널티제약(주)"))
            finally:
                os.environ.pop("SETTLEMENT_CHECKER_DIR", None)

    def test_calendar_cells(self):
        dls = [schedule.Deadline(2, "삼익제약", 11), schedule.Deadline(10, "대한뉴팜"), schedule.Deadline(10, "삼익제약", 11),
               schedule.Deadline(10, "이든파마", 9), schedule.Deadline(12, "맥널티제약")]
        v = self.view(dls)
        cal = v["calendar"][""]
        self.assertFalse(cal["weekend"])
        self.assertEqual(len(cal["cells"]), 10)                              # 마지막 마감(12일)이 든 둘째 주까지, 월~금
        self.assertEqual([c and c["day"] for c in cal["cells"]], [2, 3, 4, 5, 6, 9, 10, 11, 12, 13])
        day = {c["day"]: c for c in cal["cells"]}
        self.assertEqual((day[2]["late"], day[2]["start"], day[12]["end"], day[10]["today"]), (True, True, True, True))
        self.assertEqual((day[10]["total"], day[10]["done"], day[10]["pending"]), (3, 0, 3))
        self.assertEqual(day[10]["managers"], [("태사랑", 2), ("건스", 1)])
        self.assertEqual([(p["short"], p["hour"], p["left"]) for p in day[10]["pharmas"]],
                         [("대한뉴팜", None, 1), ("삼익제약", 11, 1), ("이든파마", 9, 1)])   # 이름순
        self.assertEqual((day[12]["pending"], day[12]["done"], day[12]["pharmas"][0]["left"]), (0, 1, 0))
        only = {c["day"]: c for c in v["calendar"]["건스"]["cells"]}
        self.assertEqual((only[10]["total"], only[2]["total"]), (1, 0))

    def test_calendar_weekend_other_month_cells_and_sheet(self):
        v = core.build_view(2026, 12, [schedule.Deadline(5, "삼익제약")], [Row("건스", "A의원", "삼익제약", "")], None,
                            dt.date(2026, 11, 30))
        cal = v["calendar"][""]                                             # 12/5 은 토요일, 1일은 화요일
        self.assertTrue(cal["weekend"])
        self.assertEqual([c and c["day"] for c in cal["cells"]], [None, None, 1, 2, 3, 4, 5])
        bare = core.build_view(2026, 12, [schedule.Deadline(4, "삼익제약", 11)], [], None, dt.date(2026, 11, 30))
        cells = [c for c in bare["calendar"][""]["cells"] if c]
        self.assertEqual([c["sheet"] for c in cells if c["day"] == 4], [[dict(name="삼익제약", hour=11)]])

    def test_tidy_name(self):
        self.assertEqual(schedule.tidy("대한뉴팡"), "대한뉴팜")
        self.assertEqual(schedule.tidy("부광유니파마(한국유니온제약"), "부광유니파마(한국유니온제약)")

    def test_entry_parsing(self):
        e = deadline_ocr.Entry(5, "국제약품(11시)")
        self.assertEqual((e.name, e.hour, e.is_notice), ("국제약품", 11, False))
        e = deadline_ocr.Entry(5, "- 코드등록도 마감")
        self.assertTrue(e.is_notice)
        self.assertEqual(deadline_ocr.Entry(5, "경보제약(오전까지)").hour, 12)

    def test_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            os.environ["SETTLEMENT_CHECKER_DIR"] = d
            store.save_month(2026, 11, [schedule.Deadline(5, "영진약품", 11)])
            self.assertEqual(store.load_month(2026, 11)[0].hour, 11)
            self.assertEqual(store.saved_months(), [(2026, 11)])


if __name__ == "__main__":
    unittest.main()
