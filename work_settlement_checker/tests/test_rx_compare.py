"""'통계 비교' 탭 연결 시험 — 가짜 캡처·rawdata·담당자 파일 (창·실제 자료 필요 없음)."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import openpyxl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rx_compare

RX_DIR = Path(__file__).resolve().parents[2] / "work_rx_rawdata_converter"
capture, compare, managers, reader = rx_compare._modules()

# 가짜 입력 화면은 읽기 시험의 것을 같이 쓴다
_spec = importlib.util.spec_from_file_location("rx_screen", RX_DIR / "tests" / "test_capture.py")
screens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(screens)

import cv2  # noqa: E402

LINES = screens.LINES                                    # (보험코드, 단가, 전월수량, 원외, 원내)
HEAD = ["처방월", "거래처", "사업자등록번호", "정산처", "보험코드", "제품", "금액", "단가", "수량(원외)", "제조사"]


@unittest.skipUnless(Path(capture.FONT_FILE).exists(), "굴림 글꼴이 없는 PC")
class SessionTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        env = mock.patch.dict(os.environ, {"SETTLEMENT_CHECKER_DIR": str(self.dir / "data"),
                                           "SETTLEMENT_RAW_DIR": str(self.dir)})
        env.start()
        self.addCleanup(env.stop)
        self.raw = self.rawdata("처방데이터_엑셀_20261130000000.xlsx")
        wb = openpyxl.Workbook()
        wb.active.title = managers.SHEET
        wb.active.append(list(managers.CLIENT_COLUMNS))
        wb.active.append(["111-11-11111", "가나의원", "가담당"])
        wb.create_sheet("분할의원" + managers.ITEM_SUFFIX).append(list(managers.ITEM_COLUMNS))
        wb.save(self.dir / "담당자.xlsx")
        self.s = rx_compare.Session()
        self.assertIsNone(self.s.set_file("master", str(self.dir / "담당자.xlsx")))

    def rawdata(self, name):
        wb = openpyxl.Workbook()
        wb.active.append(HEAD)
        for month in ("2026-08", "2026-09", "2026-10"):
            for code, price, prev, _, _ in LINES:
                wb.active.append([month, "가나의원", "111-11-11111", "정산", code, f"약{code[-3:]}", price * prev,
                                  price, prev, "가제약"])
            wb.active.append([month, "가나의원", "111-11-11111", "정산", "640000001", "빠질약", 200000, 1000, 200, "가제약"])
        wb.save(self.dir / name)
        return self.dir / name

    def png(self, lines=LINES, cover=None, **kw):
        a, boxes = screens.screen(lines, **kw)
        if cover:
            screens.cover(a, boxes[cover])
        return cv2.imencode(".png", a)[1].tobytes()

    def test_empty_state_shows_files(self):
        st = self.s.state()
        self.assertEqual((st["raw"]["name"], st["table"], st["error"]), ("2026-08 ~ 2026-10 (파일 1개)", None, None))

    def test_capture_gives_report_and_state_is_json(self):
        self.assertEqual(self.s.add(self.png(), "a.png"), dict(ok=True))
        st = self.s.state()
        json.dumps(st, ensure_ascii=False, allow_nan=False)
        self.assertEqual((st["hospital"]["biz"], st["month"], st["month_from"]),
                         ("1111111111", "2026-11", "전월수량으로 추정"))
        self.assertTrue(st["table"]["verified"])
        self.assertEqual(st["report"]["manager"], "가담당")
        self.assertEqual([i["code"] for i in st["report"]["missing"]], ["640000001"])
        self.assertTrue(st["report"]["missing"][0]["alert"])

    def test_duplicate_different_replace_remove_reset(self):
        first = self.png(LINES[:3])
        self.s.add(first, "a")
        self.assertTrue(self.s.add(first, "a again")["duplicate"])
        r = self.s.add(self.png(LINES[3:]), "other")
        self.assertTrue(r["different"])
        self.assertEqual(len(self.s.captures), 1)
        self.s.replace()
        self.assertEqual([c.name for c in self.s.captures], ["other"])
        self.s.remove(0)
        self.assertIsNone(self.s.state()["table"])

    def test_replace_keeps_the_whole_dropped_batch(self):
        self.s.add(self.png(LINES[:3]), "old")
        paths = []
        for name, part, first in (("b1.png", LINES[:3], 1), ("b2.png", LINES[3:], 4)):
            a = screens.screen(part, first=first, total=(111, 0))[0]
            (self.dir / name).write_bytes(cv2.imencode(".png", a)[1].tobytes())
            paths.append(self.dir / name)
        self.assertTrue(self.s.add_paths(paths)["different"])
        self.s.replace()
        self.assertEqual([c.name for c in self.s.captures], ["b1.png", "b2.png"])

    def test_not_a_capture_is_explained(self):
        r = self.s.add(b"nothing", "x.png")
        self.assertFalse(r["ok"])
        self.assertIn("x.png", r["error"])

    def test_unread_cell_can_be_filled_and_cleared(self):
        self.s.add(self.png(cover=(2, "qty_out")), "a")
        t = self.s.state()["table"]
        self.assertEqual([(u["seq"], u["field"]) for u in t["unread"]], [(2, "qty_out")])
        self.assertTrue(t["unread"][0]["image"].startswith("data:image/png"))
        self.assertFalse(t["verified"])
        self.assertIsNotNone(self.s.fix(2, "qty_out", "오천"))
        self.assertIsNotNone(self.s.fix(2, "qty_out", "nan"))
        self.assertIsNone(self.s.fix(2, "qty_out", "5,200"))
        t = self.s.state()["table"]
        self.assertEqual((t["verified"], t["unread"][0]["value"]), (True, 5200.0))
        self.assertIsNone(self.s.fix(2, "qty_out", ""))
        self.assertFalse(self.s.state()["table"]["verified"])

    def test_hospital_and_month_can_be_chosen(self):
        api = type("A", (rx_compare.RxApi,), {})()
        api._rx_init()
        api._rx.add(self.png(), "a")
        st = api.rx_month("2026-12")["state"]                 # 전월(11월) 자료가 없어 병원을 못 찾는다
        self.assertEqual((st["month"], st["month_from"], st["report"]), ("2026-12", "직접 지정", None))
        st = api.rx_choose("1111111111")["state"]
        self.assertEqual((st["report"]["base"], st["hospital"]["chosen"]), ("2026-10", True))

    def test_partial_newer_file_keeps_older_months(self):
        wb = openpyxl.Workbook()
        wb.active.append(HEAD)
        wb.active.append(["2026-11", "가나의원", "111-11-11111", "정산", "640000001", "빠질약", 5000, 1000, 5, "가제약"])
        wb.save(self.dir / "처방데이터_엑셀_20261204000000.xlsx")
        lines, parts, bad = self.s.raw_data()
        self.assertEqual((sorted({x.rx_month for x in lines}), len(parts), bad),
                         (["2026-08", "2026-09", "2026-10", "2026-11"], 2, []))

    def test_same_hospital_month_uses_the_later_file(self):
        before = len(self.s.raw_data()[0])
        self.rawdata("처방데이터_엑셀_20261201000000.xlsx")
        self.assertEqual(len(self.s.raw_data()[0]), before)

    def test_picked_rawdata_is_copied_in_and_bad_file_is_not(self):
        other = self.dir / "sub"
        other.mkdir()
        (other / "x.xlsx").write_bytes(b"broken")
        self.assertIsNotNone(self.s.set_file("raw", str(other / "x.xlsx")))
        self.assertEqual(len(self.s.raw_data()[1]), 1)
        named = self.raw.rename(other / "다른이름.xlsx")
        self.assertIsNone(self.s.set_file("raw", str(named)))
        self.assertIsNone(self.s.set_file("raw", str(named)))        # 같은 파일을 또 넣어도 하나
        parts = self.s.raw_data()[1]
        self.assertEqual(len(parts), 1)
        self.assertTrue(rx_compare.is_raw(parts[0][0]))
        self.assertTrue(named.exists())

    def test_new_month_asks_for_new_rawdata(self):
        from datetime import date
        self.assertIsNotNone(self.s.raw_request(date(2026, 12, 4)))      # 11월에 받은 파일뿐
        self.rawdata("처방데이터_엑셀_20261202000000.xlsx")
        self.assertIsNone(self.s.raw_request(date(2026, 12, 4)))
        self.assertIn("11월 처방", self.s.raw_request(date(2027, 1, 2)))

    def test_no_rawdata_is_said(self):
        self.raw.unlink()
        self.s.add(self.png(), "a")
        st = self.s.state()
        self.assertIn("rawdata", st["error"])
        self.assertEqual(st["table"]["count"], len(LINES))

    def test_paste_reads_clipboard_image_or_copied_files(self):
        from PIL import Image
        a = screens.screen()[0]
        with mock.patch("PIL.ImageGrab.grabclipboard", return_value=Image.fromarray(a).convert("RGBA")):
            self.assertTrue(self.s.paste()["ok"])
        self.assertEqual(self.s.captures[0].name, "붙여넣기 1")
        self.s.reset()
        p = self.dir / "c.png"
        p.write_bytes(self.png())
        with mock.patch("PIL.ImageGrab.grabclipboard", return_value=[str(p)]):
            self.assertTrue(self.s.paste()["ok"])
        for nothing in (None, ["x.txt"]):
            with mock.patch("PIL.ImageGrab.grabclipboard", return_value=nothing), \
                    mock.patch("rx_compare.clipboard_text", return_value=""):
                self.assertIn("클립보드", self.s.paste()["error"])
        self.s.reset()                                   # '경로로 복사'한 글자 경로
        with mock.patch("PIL.ImageGrab.grabclipboard", return_value=None), \
                mock.patch("rx_compare.clipboard_text", return_value=f'"{p}"'):
            self.assertTrue(self.s.paste()["ok"])
        self.assertEqual(self.s.captures[0].name, "c.png")

    def test_drop_takes_images_and_rawdata(self):
        api = type("A", (rx_compare.RxApi,), {})()
        api._rx_init()
        p = self.dir / "c.png"
        p.write_bytes(self.png())
        r = api.rx_drop([str(p), str(self.raw)])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["state"]["table"]["count"], len(LINES))


class DropRoutingTest(unittest.TestCase):
    """창에 놓은 파일: 비교 탭이 아닐 때는 지금까지와 같다."""

    def drop(self, on, paths, total=False):
        import app
        calls = []

        class Events:
            def __iadd__(self, handler):
                self.handler = handler
                return self

        events = Events()
        window = mock.MagicMock()
        window.dom.document.events.drop = events
        api = mock.MagicMock(_rx_on=on, _tot_on=total, _cur=(2026, 12))
        api.set_work_file.return_value = api.import_path.return_value = api.rx_drop.return_value = api.total_run.return_value = {}
        with mock.patch("webview.dom.DOMEventHandler", lambda fn, *a: fn):
            app._bind_drop(window, api)
            handler = window.dom.document.events.drop
        handler.handler({"dataTransfer": {"files": [{"pywebviewFullPath": p} for p in paths]}})
        return api

    def test_other_tabs_keep_the_old_behaviour(self):
        api = self.drop(False, ["a.png", "1.통계입력_2612.xlsx"])
        api.rx_drop.assert_not_called()
        api.set_work_file.assert_called_once_with("1.통계입력_2612.xlsx")
        api.import_path.assert_called_once_with("a.png", 2026, 12)

    def test_compare_tab_takes_images_and_rawdata_only(self):
        api = self.drop(True, ["a.png", "처방데이터_엑셀_1.xlsx", "1.통계입력_2612.xlsx"])
        api.rx_drop.assert_called_once_with(["a.png", "처방데이터_엑셀_1.xlsx"])
        api.import_path.assert_not_called()
        api.set_work_file.assert_called_once_with("1.통계입력_2612.xlsx")

    def test_total_tab_takes_one_excel_as_rawdata(self):
        api = self.drop(False, ["a.png", "처방데이터_엑셀_1.xlsx"], total=True)
        api.total_run.assert_called_once_with("처방데이터_엑셀_1.xlsx", False)
        api.set_work_file.assert_not_called()
        api.import_path.assert_not_called()


class CopiedPathTest(unittest.TestCase):
    """탐색기 '경로로 복사'(따옴표 붙은 글자)·여러 줄·file:/// 도 그림 파일로 읽는다."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.png = Path(self.dir.name) / "캡처 1.png"
        self.png.write_bytes(b"x")
        self.txt = Path(self.dir.name) / "메모.txt"
        self.txt.write_bytes(b"x")

    def test_quoted_path(self):
        self.assertEqual(rx_compare.text_paths(f'"{self.png}"'), [str(self.png)])

    def test_several_lines_and_non_images_are_filtered(self):
        text = f'"{self.png}"\r\n"{self.txt}"\r\n{self.dir.name}\\없는파일.png\r\n'
        self.assertEqual(rx_compare.text_paths(text), [str(self.png)])

    def test_file_url(self):
        url = "file:///" + str(self.png).replace("\\", "/").replace(" ", "%20")
        self.assertEqual(rx_compare.text_paths(url), [str(self.png).replace("\\", "/")])

    def test_plain_text_gives_nothing(self):
        self.assertEqual(rx_compare.text_paths("안녕하세요"), [])
        self.assertEqual(rx_compare.text_paths(None), [])


if __name__ == "__main__":
    unittest.main()
