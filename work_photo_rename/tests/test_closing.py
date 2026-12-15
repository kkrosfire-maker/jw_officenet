"""마감폴더 위치 규칙 — 사진 프로그램과 정산 알림이 같은 답을 받는다."""
import datetime
import os
import sys
import tempfile
import unittest
from pathlib import Path

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import closing, ledger

HEAD = ["연도", "담당자명", "상태", "거래처명", "처방월", "입력월", "제약사명", "통합", None, "특이사항"]
ENV = ("JW_CLOSE_ROOT", "SETTLEMENT_CHECKER_DIR", "APPDATA")


def make_excel(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = ledger.SHEET
    ws.append(HEAD)
    for r in rows:
        ws.append(r)
    wb.save(path)


class Case(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.root = self.dir / "02.마감"
        self.root.mkdir()
        self._old = {k: os.environ.get(k) for k in ENV}                  # 실제 폴더·설정을 건드리지 않는다
        os.environ.update(JW_CLOSE_ROOT=str(self.root), SETTLEMENT_CHECKER_DIR=str(self.dir / "data"),
                          APPDATA=str(self.dir / "appdata"))

    def tearDown(self):
        for k, v in self._old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self._tmp.cleanup()

    def file(self, rel):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
        return p


class PlaceTest(Case):
    def test_folder_is_named_after_previous_month_with_year(self):
        self.assertEqual([closing.folder(y, m).name for y, m in ((2026, 12), (2027, 1), (2027, 2), (2028, 1))],
                         ["26년 11월 마감", "26년 12월 마감", "27년 01월 마감", "27년 12월 마감"])

    def test_old_name_is_used_only_for_2026_until_november(self):
        for m in (1, 11, 12):
            (self.root / f"{m:02d}월 마감").mkdir()
        self.assertEqual([closing.folder(y, m).name for y, m in ((2026, 2), (2026, 12), (2027, 1), (2027, 2), (2025, 12))],
                         ["01월 마감", "11월 마감", "26년 12월 마감", "27년 01월 마감", "25년 11월 마감"])

    def test_place_uses_this_months_close_folder_and_previous_excel(self):
        prev = self.file("10월 마감/02.입력대기/1.통계입력_2611.xlsx")
        p = closing.place(datetime.date(2026, 12, 1), manual_dir=prev.parent)     # 지난달 폴더를 직접 골라 둔 상태
        self.assertEqual(p.jpg_dir, self.root / "26년 11월 마감" / "02.입력대기")
        self.assertEqual(p.work, p.jpg_dir / "1.통계입력_2612.xlsx")
        self.assertEqual((p.previous, p.auto), (prev, True))
        self.assertFalse(p.jpg_dir.exists())                                    # 위치만 정하고 만들지는 않는다

    def test_registered_excel_wins_and_override_changes_only_jpg_folder(self):
        mine = self.dir / "내파일.xlsx"
        mine.write_bytes(b"x")
        self.file("11월 마감/02.입력대기/1.통계입력_2612.xlsx")
        closing.register(2026, 12, mine)
        p = closing.place(datetime.date(2026, 12, 1), override=self.dir / "jpg")
        self.assertEqual((p.work, p.jpg_dir), (mine, self.dir / "jpg"))
        mine.unlink()                                                           # 등록한 파일이 없어지면 마감폴더 것
        self.assertEqual(closing.work_file(2026, 12).name, "1.통계입력_2612.xlsx")

    def test_without_close_root_uses_manual_folder(self):
        os.environ["JW_CLOSE_ROOT"] = str(self.dir / "없음")
        self.assertIsNone(closing.place(datetime.date(2026, 12, 1)))
        p = closing.place(datetime.date(2026, 12, 1), manual_dir=self.dir / "out")
        self.assertEqual((p.work, p.auto), (self.dir / "out" / "1.통계입력_2612.xlsx", False))

    def test_prepare_creates_folders_only_when_missing(self):
        d = closing.prepare(2026, 12)
        self.assertEqual(sorted(x.name for x in d.parent.iterdir()), list(closing.SUBFOLDERS))
        (self.root / "10월 마감" / "03.완료").mkdir(parents=True)                  # 이미 있는 폴더에는 입력대기만
        d = closing.prepare(2026, 11)
        self.assertEqual(sorted(x.name for x in d.parent.iterdir()), ["02.입력대기", "03.완료"])

    def test_last_years_folder_is_not_touched(self):
        old = self.file("01월 마감/입력완료/a.png").parent.parent
        self.assertEqual(closing.prepare(2027, 2), self.root / "27년 01월 마감" / "02.입력대기")
        self.assertEqual([x.name for x in old.iterdir()], ["입력완료"])


class PlanTest(Case):
    def test_creates_subfolders_and_moves_loose_excel(self):
        src = self.dir / "1.통계입력_2612.xlsx"
        src.write_bytes(b"data")
        p = closing.plan(2026, 12, current=src)
        self.assertEqual((p.excel, p.exists), ("move", False))
        self.assertFalse(p.folder.exists())                        # 계획만으로는 아무것도 만들지 않는다
        out = closing.apply(p)
        self.assertEqual(out, self.root / "26년 11월 마감" / "02.입력대기" / "1.통계입력_2612.xlsx")
        self.assertEqual((out.read_bytes(), src.exists()), (b"data", False))
        self.assertEqual(sorted(d.name for d in p.folder.iterdir()), list(closing.SUBFOLDERS))

    def test_second_run_keeps_existing_files(self):
        target = self.file("26년 12월 마감/02.입력대기/1.통계입력_2701.xlsx")
        p = closing.plan(2027, 1, current=target)
        self.assertEqual((p.excel, p.missing), ("keep", ["01.원본", "03.입력완료"]))
        closing.apply(p)
        self.assertEqual(target.read_bytes(), b"x")

    def test_excel_already_in_another_close_folder_stays(self):
        src = self.file("09월 마감/02.입력대기/1.통계입력_2611.xlsx")
        p = closing.plan(2026, 11, current=src)
        self.assertEqual(p.excel, "elsewhere")
        self.assertIsNone(closing.apply(p))
        self.assertTrue(src.exists())

    def test_differently_named_excel_stays(self):
        src = self.dir / "내가만든파일.xlsx"
        src.write_bytes(b"x")
        self.assertEqual(closing.plan(2026, 12, current=src).excel, "elsewhere")

    def test_creates_excel_from_previous_month_across_year(self):
        prev = self.dir / "1.통계입력_2612.xlsx"
        make_excel(prev, [[2026, "건스", "입력완료", "A의원", "11월", "12월", "삼익제약", None, 1, "메모"]])
        out = closing.apply(closing.plan(2027, 1, previous=prev, today=datetime.date(2027, 1, 4)))
        (r,) = ledger.read_month_rows(out, 1)
        self.assertEqual((r.hospital, r.rx_month, r.status), ("A의원", "12월", ""))
        self.assertTrue(prev.exists())

    def test_future_month_makes_folders_but_not_excel(self):
        prev = self.dir / "1.통계입력_2612.xlsx"
        make_excel(prev, [[2026, "건스", None, "A의원", "11월", "12월", "삼익제약"]])
        p = closing.plan(2027, 1, previous=prev, today=datetime.date(2026, 12, 15))
        self.assertEqual(p.excel, "later")
        self.assertIsNone(closing.apply(p))
        self.assertEqual(sorted(d.name for d in p.folder.iterdir()), list(closing.SUBFOLDERS))
        self.assertFalse(p.target.exists())

    def test_missing_root_is_an_error(self):
        os.environ["JW_CLOSE_ROOT"] = str(self.dir / "없는폴더")
        with self.assertRaises(FileNotFoundError):
            closing.plan(2026, 12)


class LedgerCarrySourceTest(Case):
    def test_new_work_excel_is_carried_from_previous_months_folder(self):
        base = self.dir / "기본파일.xlsx"
        make_excel(base, [[2026, "건스", None, "A의원", "10월", "11월", "삼익제약"]])
        prev = self.root / "10월 마감" / "02.입력대기" / "1.통계입력_2611.xlsx"
        make_excel(prev, [[2026, "건스", "입력완료", "B내과", "10월", "11월", "대원제약"]])
        today = datetime.date(2026, 12, 1)
        p = closing.place(today)
        lg = ledger.Ledger(base)
        lg.load()
        lg.set_work_path(p.work, p.previous)
        lg.record_done("a.png", "B내과", "11월", 2026, "대원제약", "12월")
        lg.wait()
        rows = ledger.read_month_rows(p.work, 12)
        self.assertEqual([(r.hospital, r.rx_month, r.status) for r in rows], [("B내과", "11월", "입력완료")])


if __name__ == "__main__":
    unittest.main()
