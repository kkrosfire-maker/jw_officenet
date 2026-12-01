"""알림 화면의 '통계이월·통계없음' 버튼 → 장부 기록 → 달력 반영. 장부 규칙 자체의 시험은 work_photo_rename/tests 에 있다."""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import core, schedule
from app import Api
from shared import ledger

HEAD = ["연도", "담당자명", None, "거래처명", "처방월", "입력월", "제약사명", "통합", None, "특이사항"]


def make(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "통계입력확인"
    ws.append(HEAD)
    for r in rows:
        ws.append(r)
    wb.save(path)


class StatusButtonTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        os.environ["SETTLEMENT_CHECKER_DIR"] = str(Path(self.d.name) / "data")      # 실제 설정 파일을 건드리지 않는다
        os.environ["JW_CLOSE_ROOT"] = str(Path(self.d.name) / "02.마감")
        self.p = Path(self.d.name) / "1.통계입력_2611.xlsx"
        make(self.p, [
            [2026, "건스", None, "A의원", "10월", "11월", "(주)이든파마", None, None, None],
            [2026, "건스", "입력완료", "A의원", "10월", "11월", "(주)이든파마", None, 1, None],
            [2026, "건스", None, "A의원", "10월", "11월", "삼익제약", None, None, "기존 메모"],
        ])
        self.api = Api()
        self.assertTrue(self.api.set_work_file(str(self.p))["ok"])

    def tearDown(self):
        os.environ.pop("SETTLEMENT_CHECKER_DIR", None)
        os.environ.pop("JW_CLOSE_ROOT", None)
        self.d.cleanup()

    def view(self, name):
        rows = ledger.read_month_rows(self.p, 11)
        v = core.build_view(2026, 11, [schedule.Deadline(10, name)], rows, None, dt.date(2026, 11, 10))
        return v["items"][0]

    def test_carry_over_counts_as_done_and_is_tagged(self):
        r = self.api.carry_over(2026, 11, "건스", "A의원", "(주)이든파마")
        self.assertEqual((r["ok"], r["count"]), (True, 1))
        i = self.view("이든파마")
        self.assertEqual((i["done"], i["carried_n"], i["total"]), (True, 1, 2))
        self.assertFalse(self.api.carry_over(2026, 11, "건스", "A의원", "(주)이든파마")["ok"])   # 두 번째는 이미 처리됨

    def test_no_stats_counts_as_done(self):
        self.assertTrue(self.api.no_stats(2026, 11, "건스", "A의원", "삼익제약")["ok"])
        i = self.view("삼익제약")
        self.assertEqual((i["done"], i["carried_n"]), (True, 0))


if __name__ == "__main__":
    unittest.main()
