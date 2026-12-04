"""캡처 읽기 시험 — 입력 화면과 같은 모양의 가짜 그림을 만들어 읽는다(창·실제 자료 필요 없음).
실제 캡처 대조는 그 파일이 있을 때만 한다.  python -X utf8 -m unittest discover -s tests -t .
"""
import ast
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import capture

HERE = Path(__file__).resolve().parent.parent
REAL = HERE.parent / "screenshots" / "2026-12" / "SS-Compare_RACeE1AtvA.png"
ANSWER = HERE / "analysis" / "capture_haedream.py"           # 실제 자료라 저장소에는 없다

COLUMNS = (("seq", 50), ("maker", 80), ("code", 65), ("product", 200), ("price", 60), ("prev_qty", 55),
           ("qty_out", 90), ("qty_in", 90), ("amount", 90))
ROW = 23
LINES = [  # (보험코드, 단가, 전월수량, 원외, 원내)
    ("600000001", 13000, 7, 4, 0), ("600000002", 80, 4100, 5200, 0), ("SB0000003", 590, 100, 250, 0),
    ("600000004", 83, 600, 2100.5, 0), ("600000005", 270, 200, 0, 500),
]


def text(d, xy, s, fill=0):
    d.text(xy, s, font=ImageFont.truetype(capture.FONT_FILE, 12, index=0), fill=fill)


def screen(lines=LINES, first=1, total=None, window=False, columns=COLUMNS, cut_amount=False):
    """입력 화면 모양의 그림(회색 배열)과 {(순번, 항목): 칸의 (x0, y0, x1, y1)}."""
    top = 160 if window else 1
    left = 4
    width = left + 1 + sum(w + 1 for _, w in columns)
    height = top + 28 + ROW * (len(lines) + 4) + 25
    im = Image.new("L", (width + 6, height), 255)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    if window:
        d.rectangle([0, 0, width + 5, top - 2], fill=238)
        for label, y in (("2026/11", 91), ("2026/12", 120)):
            d.rectangle([92, y - 3, 189, y + 15], fill=255, outline=166)
            text(d, (95, y), label, 109 if label.endswith("11") else 0)
    d.line([left, 0, left, height], fill=100)
    head_bottom = top + 28
    d.rectangle([left + 1, top, width - 1, head_bottom - 1], fill=245)
    d.line([left, head_bottom, width, head_bottom], fill=211)
    boxes, x = {}, left + 1
    edges = []
    for name, w in columns:
        word = capture.HEADERS[name]
        text(d, (x + (w - int(d.textlength(word, font=ImageFont.truetype(capture.FONT_FILE, 12)))) // 2, top + 8), word)
        edges.append((name, x, x + w))
        x += w + 1

    def put(name, x0, x1, y, s):
        if name in ("code", "product", "maker"):
            text(d, (x0 + 3, y), s)
        elif name == "seq":
            text(d, (x0 + (x1 - x0) // 2 - 6, y), s)
        else:
            f = ImageFont.truetype(capture.FONT_FILE, 12, index=0)
            text(d, (x1 - 2 - int(d.textlength(s, font=f)), y), s)

    y = head_bottom + 1
    for i, (code, price, prev, out, inn) in enumerate(lines):
        values = dict(seq=str(first + i), maker="제약", code=code, product="약", price=f"{price:,}",
                      prev_qty=f"{prev:,.2f}", qty_out=f"{out:,.2f}", qty_in=f"{inn:,.2f}",
                      amount=f"{int(price * (out + inn)):,}")
        for name, x0, x1 in edges:
            put(name, x0, x1, y + 5, values[name])
            boxes[(first + i, name)] = (x0, y, x1, y + ROW - 1)
            d.line([x1, y, x1, y + ROW - 1], fill=211)
        d.line([left, y + ROW - 1, width, y + ROW - 1], fill=211)
        y += ROW
    ty = y + 2 * ROW                                     # 빈 곳 아래의 합계 줄
    d.line([left, ty, width, ty], fill=211)
    for k in range(20):
        d.line([left + 1, ty + 1 + k, width - 1, ty + 1 + k], fill=247 - k)
    d.line([left, ty + 21, width, ty + 21], fill=211)
    out_sum, in_sum = total or (sum(r[3] for r in lines), sum(r[4] for r in lines))
    for name, x0, x1 in edges:
        d.line([x1, ty, x1, ty + 21], fill=211)
        if name == "seq":
            text(d, (x0 + 13, ty + 5), "합계")
        if name in ("qty_out", "qty_in"):
            put(name, x0, x1, ty + 5, f"{out_sum if name == 'qty_out' else in_sum:,.2f}")
    a = np.array(im)
    if cut_amount:                                       # 스크롤 막대에 마지막 칸이 잘린 모양
        a = a[:, :edges[-1][1] + 60]
    return a, boxes


def cover(a, box, x0=None, x1=None):
    """칸 위에 커서 모양(흰 속, 검은 테두리)을 그린다."""
    left, top = (x0 if x0 is not None else box[2] - 22), box[1] + 4
    pts = np.array([[left, top], [left + 11, top + 11], [left + 6, top + 11], [left + 8, top + 17], [left, top + 14]])
    cv2.fillPoly(a, [pts], 255)
    cv2.polylines(a, [pts], True, 0)


def values(m):
    return [(r.code, r.price, r.prev_qty, r.qty_out, r.qty_in) for r in m.rows]


@unittest.skipUnless(Path(capture.FONT_FILE).exists(), "굴림 글꼴이 없는 PC")
class ReadTest(unittest.TestCase):
    def test_reads_every_value_and_passes_checks(self):
        c = capture.read(screen()[0])
        m = capture.merge([c])
        self.assertEqual(values(m), [(a, float(b), float(p), float(q), float(r)) for a, b, p, q, r in LINES])
        self.assertEqual(c.totals["qty_out"], 7554.5)
        self.assertEqual(c.totals["qty_in"], 500.0)
        self.assertEqual([r.amount for r in m.rows][:2], [52000.0, 416000.0])
        self.assertEqual((m.rx_month, m.problems()), ("", []))
        self.assertTrue(m.verified)

    def test_whole_window_gives_months_and_png_bytes_work(self):
        a = screen(window=True)[0]
        c = capture.read(cv2.imencode(".png", a)[1].tobytes())
        self.assertEqual((c.rx_month, c.settle_month), ("2026-11", "2026-12"))
        self.assertEqual(len(c.rows), len(LINES))
        self.assertIsNotNone(c.hospital_image)

    def test_surrounding_margin_does_not_matter(self):
        a = cv2.copyMakeBorder(screen()[0], 40, 30, 25, 15, cv2.BORDER_CONSTANT, value=255)
        self.assertTrue(capture.merge([capture.read(a)]).verified)

    def test_covered_cell_is_unread_never_guessed_and_can_be_fixed(self):
        a, boxes = screen()
        cover(a, boxes[(2, "qty_out")])
        c = capture.read(a)
        m = capture.merge([c])
        self.assertEqual(m.unread, [(2, "qty_out")])
        self.assertIn("qty_out", m.rows[1].images)
        self.assertEqual(m.total_gap["qty_out"], 5200.0)
        self.assertFalse(m.verified)
        self.assertTrue(capture.merge([c], {(2, "qty_out"): 5200.0}).verified)
        self.assertIsNone(c.rows[1].qty_out)                      # 고친 값이 원래 읽은 것을 바꾸지 않는다

    def test_hidden_digit_never_shortens_a_number(self):
        for name, start, stop in (("price", -9, 0), ("price", -40, -22), ("qty_out", -8, 0), ("code", 2, 10),
                                  ("qty_out", -30, -24)):
            a, boxes = screen()
            x0, y0, x1, y1 = boxes[(2, name)]                     # 2번 줄: 80 / 5,200.00
            base = x0 if start >= 0 else x1
            a[y0 + 2:y1 - 2, max(base + start, x0 + 1):min(base + stop, x1) if stop <= 0 else base + stop] = 255
            r = capture.read(a).rows[1]
            want = dict(price=80.0, qty_out=5200.0, code="600000002")[name]
            self.assertIn(getattr(r, name), (None, want), f"{name} {start}")

    def test_covered_sequence_number_is_filled_from_neighbours(self):
        a, boxes = screen(first=69)
        cover(a, boxes[(71, "seq")], x0=boxes[(71, "seq")][0] + 20)
        self.assertEqual([r.seq for r in capture.read(a).rows], list(range(69, 74)))

    def test_cut_amount_column_is_ignored(self):
        c = capture.read(screen(cut_amount=True)[0])
        self.assertEqual({r.amount for r in c.rows}, {None})
        self.assertTrue(capture.merge([c]).verified)

    def test_amount_that_disagrees_is_reported(self):
        c = capture.read(screen()[0])
        m = capture.merge([c], {(1, "price"): 13001.0})
        self.assertEqual(m.wrong_amount, [1])
        self.assertFalse(m.verified)


@unittest.skipUnless(Path(capture.FONT_FILE).exists(), "굴림 글꼴이 없는 PC")
class InputRowTest(unittest.TestCase):
    """선택한 칸의 빨간 테두리와 입력 화면의 빈 줄(보험코드는 비고 단가·수량은 0)."""

    @staticmethod
    def select(a, box):
        """실제 화면처럼 칸 안쪽 가장자리에 두께 2의 빨간 테두리를 두른 색 그림."""
        out = cv2.cvtColor(a, cv2.COLOR_GRAY2BGR)
        x0, y0, x1, y1 = box
        for i in range(2):
            cv2.rectangle(out, (x0 + i, y0 + i), (x1 - 1 - i, y1 - 1 - i), (0, 0, 255), 1)
        return out

    def test_selected_value_cell_is_still_read(self):
        a, boxes = screen()
        for name in ("code", "price", "prev_qty", "qty_out", "qty_in"):
            png = cv2.imencode(".png", self.select(a, boxes[(5, name)]))[1].tobytes()
            for source in (self.select(a, boxes[(5, name)]), png):
                self.assertEqual(capture.merge([capture.read(source)]).problems(), [], name)

    def blanked(self, seq, selected="product", lines=LINES + [("000000000", 0, 0, 0, 0)]):
        a, boxes = screen(lines, total=(7554.5, 500))
        for name in ("maker", "code", "product"):
            x0, y0, x1, y1 = boxes[(seq, name)]
            a[y0:y1, x0:x1] = 255
        return self.select(a, boxes[(seq, selected)])

    def test_trailing_input_row_is_not_reported(self):
        for selected in ("product", "code", "qty_out"):
            c = capture.read(self.blanked(6, selected))
            self.assertEqual((len(c.rows), c.blank), (5, [6]), selected)
            self.assertEqual(capture.merge([c]).problems(), [], selected)

    def test_inserted_row_in_the_middle_is_not_missing(self):
        lines = LINES[:2] + [("000000000", 0, 0, 0, 0)] + LINES[2:]
        m = capture.merge([capture.read(self.blanked(3, lines=lines))])
        self.assertEqual((m.missing, m.problems()), ([], []))

    def test_empty_code_with_a_quantity_is_still_reported(self):
        a = self.blanked(2, lines=LINES)
        self.assertEqual(capture.merge([capture.read(a)]).unread, [(2, "code")])


@unittest.skipUnless(Path(capture.FONT_FILE).exists(), "굴림 글꼴이 없는 PC")
class MergeTest(unittest.TestCase):
    total = (7554.5, 500)

    def part(self, start, stop, **kw):
        return capture.read(screen(LINES[start:stop], first=start + 1, total=self.total, **kw)[0])

    def test_overlapping_captures_join_by_sequence(self):
        m = capture.merge([self.part(2, 5), self.part(0, 3)])
        self.assertEqual([r.seq for r in m.rows], [1, 2, 3, 4, 5])
        self.assertEqual(m.changed, [])
        self.assertTrue(m.verified)

    def test_incomplete_set_is_not_verified(self):
        first = capture.merge([self.part(0, 3)])                  # 뒤가 안 들어옴
        self.assertEqual(first.missing, [])
        self.assertFalse(first.verified)
        self.assertIn("합계 불일치", " ".join(first.problems()))
        gap = capture.merge([self.part(0, 2), self.part(3, 5)])   # 가운데가 빠짐
        self.assertEqual(gap.missing, [3])
        self.assertIn("빠진 순번 1개: 3", gap.problems()[0])

    def test_readable_value_from_another_capture_fills_the_hole(self):
        a, boxes = screen(LINES[:3], total=self.total)
        cover(a, boxes[(3, "price")])
        m = capture.merge([capture.read(a), self.part(2, 5), self.part(0, 2)])
        self.assertTrue(m.verified, m.problems())

    def test_same_row_changed_between_captures_uses_the_later_one_and_says_so(self):
        edited = [("600000099", *LINES[0][1:])] + LINES[1:]
        m = capture.merge([self.part(0, 5), capture.read(screen(edited, total=self.total)[0])])
        self.assertEqual(m.rows[0].code, "600000099")
        self.assertEqual(m.changed, [(1, "code", "600000001", "600000099")])

    def test_different_totals_or_month_are_refused(self):
        with self.assertRaises(capture.DifferentTable):
            capture.merge([self.part(0, 3), capture.read(screen(LINES[:3])[0])])
        a, b = self.part(0, 3, window=True), self.part(3, 5, window=True)
        b.rx_month = "2026-10"
        with self.assertRaises(capture.DifferentTable):
            capture.merge([a, b])


@unittest.skipUnless(Path(capture.FONT_FILE).exists(), "굴림 글꼴이 없는 PC")
class RefuseTest(unittest.TestCase):
    def test_not_a_capture(self):
        for bad in (np.full((200, 300), 255, np.uint8), b"not an image", b""):
            with self.assertRaises(capture.NotCapture):
                capture.read(bad)

    def test_resized_capture_is_refused_not_misread(self):
        a = screen()[0]
        for scale in (0.9, 1.25):
            with self.assertRaises(capture.NotCapture):
                capture.read(cv2.resize(a, None, fx=scale, fy=scale))

    def test_missing_required_column_is_named(self):
        with self.assertRaisesRegex(capture.NotCapture, "순번"):
            capture.read(screen(columns=COLUMNS[1:])[0])


@unittest.skipUnless(REAL.exists() and ANSWER.exists(), "실제 캡처·정답 파일이 없는 PC")
class RealCaptureTest(unittest.TestCase):
    def test_real_capture_matches_hand_typed_answer(self):
        tree = ast.parse(ANSWER.read_text(encoding="utf-8"))
        new = next(n.value.value for n in tree.body
                   if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "NEW")
        want = [(c, float(p), float(v), float(q), 0.0)
                for c, p, v, q in (r.split() for line in new.split("\n") for r in line.split("|"))]
        m = capture.merge([capture.read(REAL)])
        self.assertEqual(values(m), want)
        self.assertTrue(m.verified, m.problems())


if __name__ == "__main__":
    unittest.main()
