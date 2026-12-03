"""통계 비교 기록 시험 — 비교가 끝나면 파일로 남고, 목록·불러오기가 되고, 같은 결과는 다시 쓰지 않는다."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rx_compare
import rx_history


def state(total=1000.0, hospital="가의원", biz="111", month="2026-11", verified=True):
    return dict(captures=[], table=dict(verified=verified),
                report=dict(hospital=hospital, biz=biz, month=month, base="2026-10", manager="홍길동",
                            total=total, base_total=900.0, count=3, months=["2026-10"], makers=[("가제약", 900.0, total)]))


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.environ["SETTLEMENT_CHECKER_RX_HISTORY"] = str(Path(self.dir.name) / "기록")
        self.addCleanup(os.environ.pop, "SETTLEMENT_CHECKER_RX_HISTORY", None)

    def test_saved_only_when_there_is_a_report(self):
        self.assertIsNone(rx_history.save(dict(captures=[], report=None)))
        self.assertEqual(rx_history.items(), [])
        ident = rx_history.save(state())
        self.assertEqual(ident, "2026-11_가의원_111")
        self.assertEqual([i["id"] for i in rx_history.items()], [ident])

    def test_load_gives_back_the_saved_result_as_it_was(self):
        st = state(total=1234.0)
        ident = rx_history.save(st, datetime(2026, 12, 2, 17, 11))
        rec = rx_history.load(ident)
        self.assertEqual(rec["saved_at"], "2026-12-02 17:11")
        self.assertEqual(rec["state"]["report"]["total"], 1234.0)
        self.assertEqual(rec["state"]["report"]["makers"], [["가제약", 900.0, 1234.0]])      # JSON 이라 튜플은 목록이 된다

    def test_same_result_is_not_rewritten_but_a_changed_one_replaces_it(self):
        rx_history.save(state(), datetime(2026, 12, 2, 9, 0))
        rx_history.save(state(), datetime(2026, 12, 2, 18, 0))
        self.assertEqual(rx_history.items()[0]["saved_at"], "2026-12-02 09:00")             # 그대로면 저장 시각 유지
        rx_history.save(state(total=5000.0), datetime(2026, 12, 2, 18, 30))
        items = rx_history.items()
        self.assertEqual((len(items), items[0]["saved_at"], items[0]["total"]), (1, "2026-12-02 18:30", 5000.0))

    def test_list_is_newest_first_and_marks_unverified(self):
        rx_history.save(state(), datetime(2026, 12, 1, 10, 0))
        rx_history.save(state(hospital="나의원", biz="222", verified=False), datetime(2026, 12, 2, 10, 0))
        items = rx_history.items()
        self.assertEqual([i["hospital"] for i in items], ["나의원", "가의원"])
        self.assertEqual([i["verified"] for i in items], [False, True])
        self.assertNotIn("state", items[0])

    def test_awkward_names_and_bad_ids(self):
        ident = rx_history.save(state(hospital='중앙/의원:(인천) "본점"'))
        self.assertTrue((Path(os.environ["SETTLEMENT_CHECKER_RX_HISTORY"]) / f"{ident}.json").is_file())
        for bad in ("../x", "a/b", "", None, "없는기록"):
            self.assertIsNone(rx_history.load(bad))

    def test_broken_file_is_skipped(self):
        rx_history.save(state())
        (Path(os.environ["SETTLEMENT_CHECKER_RX_HISTORY"]) / "깨진.json").write_text("{", encoding="utf-8")
        self.assertEqual(len(rx_history.items()), 1)
        self.assertIsNone(rx_history.load("깨진"))

    def test_delete_removes_only_that_record(self):
        first = rx_history.save(state())
        second = rx_history.save(state(hospital="나의원", biz="222"))
        self.assertTrue(rx_history.delete(first))
        self.assertEqual([i["id"] for i in rx_history.items()], [second])
        for bad in (first, "../x", "", None):
            self.assertFalse(rx_history.delete(bad))

    def test_deleted_record_of_current_work_is_not_saved_again(self):
        api = rx_compare.RxApi()
        api._rx_init()
        current = [state()]
        api._rx.state = lambda: current[0]
        ident = api._rx_result()["history"][0]["id"]
        self.assertEqual(api.rx_delete(ident)["history"], [])
        self.assertEqual(api._rx_result()["history"], [])          # 탭을 다시 열어도 되살아나지 않는다
        current[0] = state(total=5000.0)                            # 결과가 달라지면 새로 남긴다
        self.assertEqual(len(api._rx_result()["history"]), 1)


if __name__ == "__main__":
    unittest.main()
