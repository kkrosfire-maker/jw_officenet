"""'마감폴더 만들기' 버튼(API) → 폴더·엑셀 이동·등록. 폴더 규칙 자체의 시험은 work_photo_rename/tests/test_closing.py."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import Api

HEAD = ["연도", "담당자명", "상태", "거래처명", "처방월", "입력월", "제약사명", "통합", None, "특이사항"]
ENV = ("SETTLEMENT_CHECKER_DIR", "JW_CLOSE_ROOT")


class FolderButtonTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.root = self.dir / "02.마감"
        self.root.mkdir()
        self._old = {k: os.environ.get(k) for k in ENV}
        os.environ.update(SETTLEMENT_CHECKER_DIR=str(self.dir / "data"), JW_CLOSE_ROOT=str(self.root))

    def tearDown(self):
        for k, v in self._old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self._tmp.cleanup()

    def test_moves_and_remembers_the_excel(self):
        src = self.dir / "1.통계입력_2612.xlsx"
        wb = openpyxl.Workbook()
        wb.active.title = "통계입력확인"
        wb.active.append(HEAD)
        wb.active.append([2026, "건스", None, "A의원", "11월", "12월", "삼익제약"])
        wb.save(src)
        api = Api()
        self.assertTrue(api.set_work_file(src)["ok"])
        plan = api.folder_plan(2026, 11)
        self.assertEqual((plan["excel"], plan["name"], plan["input_month"]), ("move", "26년 11월 마감", 12))
        self.assertEqual(api.make_folder(2026, 11)["excel"], "move")
        self.assertEqual(api._work_file(2026, 12), self.root / "26년 11월 마감" / "02.입력대기" / src.name)
        self.assertEqual(api.folder_plan(2026, 11)["excel"], "keep")
        self.assertFalse(api.folder_plan(2026, 13)["ok"])


if __name__ == "__main__":
    unittest.main()
