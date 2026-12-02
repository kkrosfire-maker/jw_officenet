"""이미 만든 결과 사진을 다시 열어 문구(제약사 등)를 고쳐 저장하는 흐름 테스트."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ledger
import labeling
import saving
from tests.test_ledger import col, sheet
from tests import test_saving
from tests.test_saving import IMG, RECT, TODAY, read_jpg


class LabelBandDetectTest(unittest.TestCase):
    def test_detects_band_on_saved_photo_and_strips_it(self):
        result = labeling.render(IMG, "다솜의원 10월 명문제약", RECT)
        self.assertTrue(labeling.has_label_band(result))
        stripped = labeling.strip_label_band(result)
        self.assertEqual(stripped.shape[0], result.shape[0] - labeling.BAND_H)

    def test_plain_photos_are_not_taken_for_saved_ones(self):
        self.assertFalse(labeling.has_label_band(np.full((1500, 2500, 3), 200, np.uint8)))      # 2500 폭이지만 띠 없음
        self.assertFalse(labeling.has_label_band(np.full((1500, 2500, 3), 255, np.uint8)))      # 온통 흰색(글자 없음)
        self.assertFalse(labeling.has_label_band(IMG))                                          # 폭이 다름


class EditSavedPhotoTest(unittest.TestCase):
    setUp, tearDown = test_saving.SavePhotoTest.setUp, test_saving.SavePhotoTest.tearDown
    _wait, _save = test_saving.SavePhotoTest._wait, test_saving.SavePhotoTest._save

    def _first(self, pharma):
        res = self._save(pharma=pharma, source="orig.png")
        self._wait()
        return res.path

    def _fix(self, old_path, old_pharma, new_pharma, status=ledger.DONE):
        img = labeling.strip_label_band(read_jpg(old_path))
        rep = {"path": str(old_path), "hospital": "다솜의원", "month": "10월", "pharma": old_pharma, "status": ledger.DONE}
        res = saving.save_photo(img, str(old_path), "다솜의원", new_pharma, [], "10월", out_dir=self.out,
                                ledger=self.ledger, settings=self.settings, status=status, today=TODAY,
                                replace=rep)
        self._wait()
        return res

    def test_wrong_pharma_row_goes_back_to_pending_and_right_one_is_completed(self):
        old = self._first("안국뉴팜(주)")                       # 기본파일의 4번 줄(안국뉴팜)이 입력완료가 된다
        work = self.out / "1.통계입력_2611.xlsx"
        self.assertEqual(col(sheet(work), 3)[2], "입력완료")
        res = self._fix(old, "안국뉴팜(주)", "명문제약")
        ws = sheet(work)
        status, pharma = col(ws, 3), col(ws, 7)
        self.assertIsNone(status[2])                          # 틀린 안국뉴팜 줄은 미처리로 복귀
        self.assertEqual(pharma[:2], ["명문제약", "명문제약"])
        self.assertEqual(status[:2], ["입력완료", "입력완료"])    # 명문제약 두 줄 모두 입력완료 (원래 1 + 새로 1)
        self.assertEqual(len(status), 4)                      # 이번 달 줄 수는 그대로
        self.assertFalse(old.exists())
        self.assertEqual(res.path.name, "다솜의원 10월 명문제약.jpg")

    def test_new_pharma_without_pending_row_renames_wrong_row_in_place(self):
        old = self._first("신규오타")
        work = self.out / "1.통계입력_2611.xlsx"
        before = len(col(sheet(work), 7))
        self._fix(old, "신규오타", "신규정답")
        ws = sheet(work)
        self.assertEqual(len(col(ws, 7)), before)
        self.assertIn("신규정답", col(ws, 7))
        self.assertNotIn("신규오타", col(ws, 7))
        self.assertEqual(col(ws, 3)[col(ws, 7).index("신규정답")], "입력완료")
        self.assertFalse(old.exists())
        self.assertTrue((self.out / "다솜의원 10월 신규정답.jpg").exists())

    def test_same_name_keeps_filename_without_number_and_leaves_excel_alone(self):
        old = self._first("신규제약")
        work = self.out / "1.통계입력_2611.xlsx"
        rows = [[c.value for c in r] for r in sheet(work).iter_rows(min_row=2)]
        res = self._fix(old, "신규제약", "신규제약")
        self.assertEqual(res.path, old)                       # '신규제약2' 가 되지 않고 같은 이름으로 교체
        self.assertTrue(old.exists())
        self.assertEqual([[c.value for c in r] for r in sheet(work).iter_rows(min_row=2)], rows)

    def test_wrong_row_not_in_this_months_excel_falls_back_to_normal_record(self):
        img = labeling.strip_label_band(labeling.render(IMG, "다솜의원 10월 엉뚱제약", RECT))
        stray = self.out / "다솜의원 10월 엉뚱제약.jpg"
        self.out.mkdir(parents=True, exist_ok=True)
        labeling.save_jpg(labeling.render(IMG, "다솜의원 10월 엉뚱제약", RECT), stray)
        rep = {"path": str(stray), "hospital": "다솜의원", "month": "10월", "pharma": "엉뚱제약", "status": ledger.DONE}
        saving.save_photo(img, str(stray), "다솜의원", "정상제약", [], "10월", out_dir=self.out, ledger=self.ledger,
                          settings=self.settings, today=TODAY, replace=rep)
        self._wait()
        self.assertIn("정상제약", col(sheet(self.out / "1.통계입력_2611.xlsx"), 7))
        self.assertFalse(stray.exists())


if __name__ == "__main__":
    unittest.main()
