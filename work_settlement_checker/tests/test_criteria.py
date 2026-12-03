"""정산불가 기준 시험 — 대시보드 파일을 읽기만 하고, 표를 안 고친 줄만 대화 최신값을 따로 보여준다."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import criteria


class CriteriaTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file = Path(self.dir.name) / "dashboard.json"
        os.environ["SETTLEMENT_CHECKER_CRITERIA"] = str(self.file)
        self.addCleanup(os.environ.pop, "SETTLEMENT_CHECKER_CRITERIA", None)

    def write(self, *rows):
        self.file.write_text(json.dumps(dict(criteria=list(rows), history=[]), ensure_ascii=False), encoding="utf-8")

    def test_latest_value_only_for_rows_not_yet_applied(self):
        base = dict(ua="10만원", ub="3개월", uc="없음", a="20만원", b="3개월", c="없음", src="대화")
        self.write(dict(base, n="나제약", flag="변경", dt="2026-09-01"), dict(base, n="가제약", flag="반영", upd="2026-10-02"))
        before = self.file.read_bytes()
        rows = criteria.load()["rows"]
        self.assertEqual([r["name"] for r in rows], ["가제약", "나제약"])
        self.assertEqual((rows[0]["latest"], rows[0]["source"], rows[0]["updated"]), (["", "", ""], "", "2026-10-02"))
        self.assertEqual((rows[1]["latest"], rows[1]["source"], rows[1]["updated"]), (["20만원", "", ""], "대화", "2026-09-01"))
        self.assertEqual(self.file.read_bytes(), before)

    def test_missing_or_broken_file_reports_error(self):
        self.assertFalse(criteria.load()["ok"])
        self.file.write_text("{", encoding="utf-8")
        result = criteria.load()
        self.assertFalse(result["ok"])
        self.assertIn("읽지 못했습니다", result["error"])


if __name__ == "__main__":
    unittest.main()
