import time

from tests.test_ledger import LedgerTestCase, col, sheet
import ledger


class NoStatsTest(LedgerTestCase):
    def status(self, hospital="다솜의원"):
        return ledger.month_status(ledger.MasterExcel(str(self.base)).rows, hospital, "10월", 2026)

    def test_month_status_counts_rows(self):
        self.assertEqual(self.status(), {"명문제약": ["입력완료", ""], "안국뉴팜": [""]})

    def test_on_then_off_keeps_done_rows(self):
        args = (str(self.base), "다솜의원", "10월", 2026, "명문제약")
        self.assertEqual(ledger.set_nostats(*args, True, "11월"), 1)
        self.assertEqual(self.status()["명문제약"], ["입력완료", "통계없음"])
        self.assertEqual(ledger.set_nostats(*args, False), 1)
        self.assertEqual(self.status()["명문제약"], ["입력완료", ""])

    def test_adds_row_when_missing(self):
        before = len(col(sheet(self.base), 4))
        ledger.set_nostats(str(self.base), "다솜의원", "10월", 2026, "새제약", True, "11월")
        self.assertEqual(len(col(sheet(self.base), 4)), before + 1)
        self.assertEqual(self.status()["새제약"], ["통계없음"])

    def test_ledger_writes_in_background(self):
        work = self.dir / "work.xlsx"
        work.write_bytes(self.base.read_bytes())
        book = ledger.Ledger(self.base)
        book.load()
        book.set_work_path(work)
        book.set_nostats("다솜의원", "10월", 2026, "안국뉴팜", True, "11월")
        events = []
        end = time.time() + 10
        while not events and time.time() < end:
            events = book.poll()
            time.sleep(0.05)
        self.assertEqual([e.kind for e in events], ["status"])
        self.assertEqual(book.month_status("다솜의원", "10월", 2026)["안국뉴팜"], ["통계없음"])
        self.assertEqual(book.pending, 0)
