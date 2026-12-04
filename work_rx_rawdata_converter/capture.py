"""통계 입력 화면(`처방전입력`) 캡처 읽기 — 캡처 해석은 이 모듈에만 둔다.

  - 화면 글자는 번짐 없는 굴림 12px 라서, Windows 글꼴로 만든 본과 점 하나까지 같을 때만 읽는다.
    다르면 추측하지 않고 못 읽은 칸(None)으로 두며 그 칸의 그림을 남긴다.
  - 선택한 칸의 빨간 테두리는 지우고 읽는다(색이 있는 캡처에서).
  - 입력용 빈 줄(보험코드 칸이 비고 단가·수량이 0이거나 빈 줄)은 못 읽은 것이 아니라 자료가 없는 줄이다.
  - 원본 크기의 캡처만 읽힌다(JPG 압축·크기 변경은 읽지 않는다).
  - 창 전체든 표만 자른 것이든 된다. 머리글 줄과 REQUIRED 열이 보여야 한다.
  - 처방월·정산월은 창 전체 캡처에만 있다. 거래처명은 칸이 잘려 읽지 않고 그림만 남긴다.
  - 긴 표는 여러 장을 merge() 로 순번에 따라 이어 붙이고 화면의 '합계' 줄과 맞춰 본다.

  python -X utf8 capture.py <캡처.png> [캡처2.png ...]     읽은 결과와 검증을 출력
"""
import re
import string
import sys
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_FILE = r"C:\Windows\Fonts\gulim.ttc"
_LINE = (210, 212)                  # 표 격자선 회색(211). 넓게 잡으면 합계 줄의 그라데이션이 선이 된다
_BORDER = (95, 105)                 # 창 테두리 — 세로선으로 봐야 순번 열이 잘린다
_INK, _INK_DIM = 128, 140           # 글자로 보는 밝기(처방월은 흐린 회색 글자)
_HEAD_HEIGHT = 28
_ROW_MIN, _ROW_MAX = 15, 24         # 줄 높이(보통 22). 더 낮으면 합계 줄에 가린 조각, 더 높으면 빈 곳
_GLYPH_ROWS = 14                    # 숫자 윗줄부터 글자 본의 높이
_MAX_GAP = 4                        # 한 값 안의 글자 사이 빈 칸. 더 벌어지면 가려진 글자가 있다고 본다
_MAX_MARGIN = 3                     # 오른쪽 맞춤 숫자의 여백(칸 그림 기준 보통 0~2). 더 크면 끝 글자가 가려졌다

# 항목 → 머리글. REQUIRED 는 없으면 읽지 않는다.
HEADERS = {"seq": "순번", "code": "보험코드", "price": "단가", "prev_qty": "전월수량", "qty_out": "수량(원외)",
           "qty_in": "수량(원내)", "amount": "합계금액", "maker": "제조사", "product": "제품"}
REQUIRED = ("seq", "code", "price", "prev_qty", "qty_out", "qty_in")
VALUES = ("code", "price", "prev_qty", "qty_out", "qty_in")       # 못 읽으면 알려야 하는 칸
QTY_FIELDS = ("qty_out", "qty_in")

_INT = r"-?(?:\d{1,3}(?:,\d{3})*)"
_FORMAT = {"price": _INT + r"(?:\.\d+)?", "amount": _INT + r"(?:\.\d+)?",
           "prev_qty": _INT + r"\.\d\d", "qty_out": _INT + r"\.\d\d", "qty_in": _INT + r"\.\d\d"}
_CODE = re.compile(r"\d{9}|[A-Z]{2}\d{7}")
_MONTH = re.compile(r"(20\d\d)/(0[1-9]|1[0-2])")
_DIGITS = "0123456789"


class NotCapture(ValueError):
    """읽을 수 있는 입력 화면 캡처가 아니다."""


class DifferentTable(ValueError):
    """이어 붙이려는 캡처가 서로 다른 표다."""


@dataclass
class Row:
    seq: int
    code: "str | None" = None
    price: "float | None" = None
    prev_qty: "float | None" = None
    qty_out: "float | None" = None
    qty_in: "float | None" = None
    amount: "float | None" = None                       # 화면의 합계금액(칸이 잘리면 None)
    images: dict = field(default_factory=dict, repr=False, compare=False)   # 항목 → 칸 그림


@dataclass
class Capture:
    rows: list
    totals: dict                                        # qty_out·qty_in·amount → 화면 합계(못 읽으면 None)
    rx_month: str = ""                                  # 'YYYY-MM', 창 전체 캡처가 아니면 ''
    settle_month: str = ""
    hospital_image: object = field(default=None, repr=False)
    name: str = ""
    blank: list = field(default_factory=list)           # 입력용 빈 줄의 순번(rows 에 넣지 않는다)


# ── 글자 ───────────────────────────────────────────────────────────────

@lru_cache(maxsize=None)
def _font():
    try:
        return ImageFont.truetype(FONT_FILE, 12, index=0)
    except OSError as e:
        raise NotCapture(f"화면 글꼴(굴림)을 열 수 없습니다: {FONT_FILE}") from e


def _render(s):
    im = Image.new("1", (14 * len(s) + 20, 30), 0)
    d = ImageDraw.Draw(im)
    d.fontmode = "1"                                    # 번짐 없이
    d.text((5, 5), s, font=_font(), fill=1)
    return np.array(im)


def _trim(a):
    ys, xs = np.where(a)
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1] if len(xs) else a[:0, :0]


@lru_cache(maxsize=None)
def _glyphs(chars):
    """[(글자, 점 모양)] — 넓은 것부터. 세로 위치는 숫자 윗줄 기준(쉼표·마침표·빼기표를 높이로 구분)."""
    top = int(np.where(_render("0"))[0].min())
    out = []
    for ch in chars:
        a = _render(ch)
        xs = np.where(a.any(axis=0))[0]
        out.append((ch, a[top:top + _GLYPH_ROWS, xs.min():xs.max() + 1]))
    return tuple(sorted(out, key=lambda g: -g[1].shape[1]))


def _match(cell, chars, level=_INK):
    """칸 그림 → (글자, 오른쪽 여백). 본과 한 점이라도 다르거나 글자 사이가 벌어지면 (None, None)."""
    ink = cell < level
    ys, xs = np.where(ink)
    if not len(xs):
        return None, None
    width = ink.shape[1]
    ink = np.pad(ink[ys.min():], ((0, _GLYPH_ROWS), (0, 16)))[:_GLYPH_ROWS]
    x, end, out = int(xs.min()), int(xs.max()), ""
    last = x
    while x <= end:
        if not ink[:, x].any():
            x += 1
            continue
        if x - last > _MAX_GAP:
            return None, None
        for ch, a in _glyphs(chars):
            w = a.shape[1]
            if np.array_equal(ink[:, x:x + w], a):
                out += ch
                x += w
                last = x
                break
        else:
            return None, None
    return out, width - 1 - end


def _find(ink, word):
    """그림에서 글자가 점 그대로 있는 위치 [(x, y)] — 위에서부터."""
    want = _trim(_render(word)).astype(np.float32)
    if ink.shape[0] < want.shape[0] or ink.shape[1] < want.shape[1]:
        return []
    res = cv2.matchTemplate(ink.astype(np.float32), want, cv2.TM_SQDIFF)
    ys, xs = np.where(res < 0.5)
    return sorted(zip(xs.tolist(), ys.tolist()), key=lambda p: (p[1], p[0]))


# ── 표 ─────────────────────────────────────────────────────────────────

def _between(v, lo_hi):
    return (v >= lo_hi[0]) & (v <= lo_hi[1])


def _runs_of(flags):
    """참이 이어진 구간 [(시작, 끝)]."""
    out = []
    for i in np.where(flags)[0].tolist():
        if out and i - out[-1][1] <= 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return out


def _headers(ink):
    """머리글 줄의 {항목: (x, y, 너비)}. 보험코드 머리글을 기준으로 같은 높이에서 찾는다."""
    code = _find(ink, HEADERS["code"])
    if not code:
        raise NotCapture("'보험코드' 머리글을 찾지 못했습니다. 입력 화면을 원본 크기 그대로(PNG) 캡처해 주세요.")
    y = code[0][1]
    band = ink[max(y - 4, 0): y + 18]
    found = {}
    for name, word in HEADERS.items():
        hits = _find(band, word)
        if hits:                                        # '합계금액' 안의 '합계'처럼 겹치는 낱말은 없다
            found[name] = (hits[0][0], y, _trim(_render(word)).shape[1])
    missing = [HEADERS[n] for n in REQUIRED if n not in found]
    if missing:
        raise NotCapture(f"머리글을 찾지 못했습니다: {', '.join(missing)} — 이 열들이 보이게 캡처해 주세요.")
    return found


def _layout(g, head):
    """→ ({항목: (왼쪽, 오른쪽)}, 자료 줄 [(위, 아래)], 합계 줄 또는 None, 머리글 줄 위쪽)."""
    line = _between(g, _LINE)
    x0 = head["seq"][0]
    x1 = head["qty_in"][0] + head["qty_in"][2]
    ys = [r[1] for r in _runs_of(line[:, x0:x1].mean(axis=1) > 0.6)]
    head_y = head["code"][1]
    ys = [y for y in ys if y > head_y + 8]
    if not ys or ys[0] > head_y + 30:
        raise NotCapture("표의 가로줄을 찾지 못했습니다.")
    bottom = ys[0]

    total = None
    label = _find(g[bottom:, : x0 + 60] < _INK, "합계")
    if label:
        ty = bottom + label[0][1]
        above = [y for y in ys if y < ty]
        below = [y for y in ys if y > ty + 8]
        if above:
            total = (above[-1] + 1, below[0] if below else min(ty + 16, g.shape[0]))
    limit = total[0] if total else g.shape[0]

    data = []
    for a, b in zip(ys, ys[1:]):
        if b > limit or b - a - 1 > _ROW_MAX:
            break
        if b - a - 1 >= _ROW_MIN:
            data.append((a + 1, b))
    if not data:
        raise NotCapture("자료 줄이 없습니다.")

    upright = line | _between(g, _BORDER)
    stack = np.concatenate([upright[a:b] for a, b in data])
    walls = _runs_of(stack.mean(axis=0) > 0.6)
    columns = {}
    for name, (x, _, w) in head.items():
        middle = x + w // 2
        left = max((r[1] for r in walls if r[1] < middle), default=-1)
        right = min((r[0] for r in walls if r[0] > middle), default=None)
        if right is not None:                           # 오른쪽 선이 없으면 칸이 잘린 것(합계금액에서 흔하다)
            columns[name] = (left + 1, right)
    cut = [HEADERS[n] for n in REQUIRED if n not in columns]
    if cut:
        raise NotCapture(f"칸이 잘렸습니다: {', '.join(cut)} — 이 열 전체가 보이게 캡처해 주세요.")
    return columns, data, total, max(bottom - _HEAD_HEIGHT, 0)


def _cell(g, x, y):
    return g[y[0] + 1:y[1] - 1, x[0] + 2:x[1] - 2]


def _value(cell, name):
    if name == "seq":
        s, _ = _match(cell, _DIGITS)
        return int(s) if s else None
    if name == "code":
        s, _ = _match(cell, _DIGITS + string.ascii_uppercase)
        return s if s and _CODE.fullmatch(s) else None
    s, margin = _match(cell, _DIGITS + ",.-")
    if s is None or margin > _MAX_MARGIN or not re.fullmatch(_FORMAT[name], s):
        return None
    return float(s.replace(",", ""))


def _empty(cell):
    """글자가 하나도 없는 칸."""
    return not (cell < _INK).any()


def _input_row(values, cells):
    """입력하려고 비어 있는 줄인가: 보험코드가 비어 있고 단가·수량이 모두 0 이거나 빈 칸.
    글자가 있는데 못 읽은 칸은 빈 칸이 아니므로 그대로 '못 읽은 칸'이 된다."""
    return _empty(cells["code"]) and all(values[n] == 0 or _empty(cells[n]) for n in VALUES if n != "code")


def _months(g, head_top):
    """표 위의 처방월·정산월 칸. 같은 x 에 위아래로 두 날짜가 있을 때만 읽는다(하나만 보이면 어느 쪽인지 모른다)."""
    ink = g[:head_top] < _INK_DIM
    found = []
    for x, y in _find(ink, "20"):
        s, _ = _match(g[y:y + 13, x:x + 46], _DIGITS + "/", _INK_DIM)
        m = s and _MONTH.fullmatch(s)
        if m:
            found.append((x, y, f"{m.group(1)}-{m.group(2)}"))
    for i, (x, y, month) in enumerate(found):
        under = next((f for f in found[i + 1:] if abs(f[0] - x) <= 2 and 15 <= f[1] - y <= 45), None)
        if under:
            return month, under[2], g[max(y - 4, 0): y + 15, x + 210: x + 320].copy()
    return "", "", None


def _gray(source):
    if isinstance(source, np.ndarray):
        return source if source.ndim == 2 else cv2.cvtColor(source[:, :, :3], cv2.COLOR_BGR2GRAY)
    data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    g = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE) if data else None
    if g is None:
        raise NotCapture("이미지를 열 수 없습니다.")
    return g


def _unselected(g, source):
    """선택한 칸의 빨간 테두리를 흰색으로 지운 회색 그림. 테두리가 칸 안쪽 위아래 줄까지 들어와 글자로 읽히기 때문."""
    if isinstance(source, np.ndarray):
        color = source if source.ndim == 3 else None
    else:
        data = source if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
        color = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if color is None:
        return g
    b, green, r = (color[:, :, i] for i in range(3))
    out = g.copy()
    out[(r >= 180) & (green <= 90) & (b <= 90)] = 255
    return out


def read(source, name=""):
    """캡처(파일 경로·PNG 바이트·배열) → Capture. 표를 찾지 못하면 NotCapture."""
    g = _gray(source)
    if not name and isinstance(source, (str, Path)):
        name = Path(source).name
    columns, data, total, head_top = _layout(g, _headers(g < _INK))
    g = _unselected(g, source)

    read_rows = []
    for y in data:
        cells = {n: _cell(g, x, y).copy() for n, x in columns.items()}
        values = {n: _value(c, n) for n, c in cells.items() if n not in ("maker", "product")}
        if all(values.get(n) is None for n in VALUES) and y[1] - y[0] < 20:
            continue                                    # 아래가 잘려 아무것도 읽히지 않는 조각
        read_rows.append((values, cells))
    # 순번은 화면에서 이어지므로, 대부분의 줄이 가리키는 첫 번호로 모든 줄의 번호를 정한다(가려진 칸 보정)
    starts = Counter(v["seq"] - i for i, (v, _) in enumerate(read_rows) if v.get("seq") is not None)
    if not starts:
        raise NotCapture("순번을 읽지 못했습니다.")
    start = starts.most_common(1)[0][0]
    rows, blank = [], []
    for i, (v, c) in enumerate(read_rows):
        if _input_row(v, c):
            blank.append(start + i)
        else:
            rows.append(Row(**{**v, "seq": start + i}, images=c))
    if not rows:
        raise NotCapture("자료 줄이 없습니다.")

    totals = dict.fromkeys(QTY_FIELDS + ("amount",))
    if total:
        for n in totals:
            if n in columns:
                totals[n] = _value(_cell(g, columns[n], total), n)
    rx, settle, hospital = _months(g, head_top)
    return Capture(rows, totals, rx, settle, hospital, name, blank)


# ── 여러 장 ────────────────────────────────────────────────────────────

@dataclass
class Merged:
    rows: list                                          # 순번 순
    totals: dict
    rx_month: str = ""
    settle_month: str = ""
    hospital_image: object = field(default=None, repr=False)
    changed: list = field(default_factory=list)         # (순번, 항목, 앞 캡처 값, 뒤 캡처 값) — 뒤 것을 쓴다
    blank: set = field(default_factory=set)             # 입력용 빈 줄의 순번 — 빠진 순번으로 치지 않는다

    @property
    def missing(self):
        """1번부터 마지막 순번까지에서 빠진 순번."""
        have = {r.seq for r in self.rows}
        return [n for n in range(1, max(have, default=0) + 1) if n not in have and n not in self.blank]

    @property
    def unread(self):
        return [(r.seq, n) for r in self.rows for n in VALUES if getattr(r, n) is None]

    @property
    def wrong_amount(self):
        """단가 × 수량이 화면의 합계금액과 다른 순번."""
        return [r.seq for r in self.rows
                if None not in (r.price, r.qty_out, r.qty_in, r.amount)
                and abs(r.price * (r.qty_out + r.qty_in) - r.amount) >= 1]

    @property
    def total_gap(self):
        """{수량 항목: 화면 합계 − 읽은 합} — 맞는 항목은 0, 화면 합계를 못 읽었으면 None."""
        return {n: None if self.totals.get(n) is None
                else round(self.totals[n] - sum(getattr(r, n) or 0 for r in self.rows), 2) for n in QTY_FIELDS}

    @property
    def verified(self):
        return not (self.missing or self.unread or self.wrong_amount) and all(v == 0 for v in self.total_gap.values())

    def problems(self):
        """사람에게 보여 줄 확인할 것. 비어 있으면 검증을 통과했다."""
        out = []
        if self.missing:
            out.append(f"빠진 순번 {len(self.missing)}개: {_spans(self.missing)} — 그 부분을 더 캡처해 주세요.")
        if self.unread:
            out.append("못 읽은 칸: " + ", ".join(f"{s}번 {HEADERS[n]}" for s, n in self.unread))
        if self.wrong_amount:
            out.append(f"단가×수량이 합계금액과 다른 순번: {_spans(self.wrong_amount)}")
        gap = self.total_gap
        if any(v is None for v in gap.values()):
            out.append("'합계' 줄이 보이지 않아 전체가 다 들어왔는지 확인하지 못했습니다.")
        for n, v in gap.items():
            if v:
                out.append(f"{HEADERS[n]} 합계 불일치: 화면 {self.totals[n]:,.2f}, 읽은 합 {self.totals[n] - v:,.2f} "
                           f"({abs(v):,.2f} {'모자람' if v > 0 else '넘침'}) — 아직 안 찍은 줄이나 못 읽은 칸이 있습니다.")
        return out


def _spans(numbers):
    """[1,2,3,7] → '1~3, 7'"""
    return ", ".join(str(a) if a == b else f"{a}~{b}" for a, b in _runs_of(np.isin(np.arange(max(numbers) + 1), numbers)))


def merge(captures, fixes=None):
    """같은 표를 나눠 찍은 캡처들(넣은 순서) → Merged. fixes = {(순번, 항목): 사람이 고친 값}.
    처방월이나 화면 합계가 다르면 DifferentTable."""
    if not captures:
        raise ValueError("캡처가 없습니다.")
    totals = dict.fromkeys(QTY_FIELDS + ("amount",))
    months = {"rx_month": "", "settle_month": ""}
    hospital = None
    rows, changed = {}, []
    for c in captures:
        for n, v in c.totals.items():
            if v is not None and totals[n] is not None and v != totals[n]:
                raise DifferentTable(f"화면 합계가 다른 캡처입니다({HEADERS[n]} {totals[n]:,.2f} / {v:,.2f}). "
                                     "다른 병원이거나 그 사이에 입력이 바뀌었습니다.")
            totals[n] = totals[n] if v is None else v
        for n in months:
            v = getattr(c, n)
            if v and months[n] and v != months[n]:
                raise DifferentTable(f"처방월·정산월이 다른 캡처입니다({months[n]} / {v}).")
            months[n] = months[n] or v
        hospital = c.hospital_image if hospital is None else hospital
        for new in c.rows:
            old = rows.get(new.seq)
            if old is None:
                rows[new.seq] = Row(**{k: v for k, v in vars(new).items() if k != "images"}, images=dict(new.images))
                continue
            for n in VALUES + ("amount",):
                a, b = getattr(old, n), getattr(new, n)
                if b is None:
                    continue
                if a is not None and a != b:
                    changed.append((new.seq, n, a, b))
                if a != b:
                    setattr(old, n, b)
                    if n in new.images:
                        old.images[n] = new.images[n]
    for (seq, n), v in (fixes or {}).items():
        if seq in rows and n in VALUES:
            setattr(rows[seq], n, v)
    return Merged([rows[s] for s in sorted(rows)], totals, months["rx_month"], months["settle_month"], hospital, changed,
                  {s for c in captures for s in c.blank})


def main(argv=None):
    paths = argv if argv is not None else sys.argv[1:]
    if not paths:
        print(__doc__)
        return 1
    try:
        captures = [read(p) for p in paths]
        m = merge(captures)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    for c in captures:
        print(f"{c.name}: {len(c.rows)}줄 (순번 {c.rows[0].seq}~{c.rows[-1].seq})")
    print(f"\n처방월 {m.rx_month or '(안 보임)'} · 정산월 {m.settle_month or '(안 보임)'}")
    print("순번  보험코드      단가     전월수량    원외수량    원내수량")
    show = lambda v, spec: "?" if v is None else format(v, spec)
    for r in m.rows:
        print(f"{r.seq:>4}  {show(r.code, '<10')} {show(r.price, '>8,.0f')} {show(r.prev_qty, '>11,.2f')}"
              f" {show(r.qty_out, '>11,.2f')} {show(r.qty_in, '>11,.2f')}")
    print(f"\n{len(m.rows)}줄, 화면 합계 원외 {show(m.totals['qty_out'], ',.2f')} / 원내 {show(m.totals['qty_in'], ',.2f')}")
    for seq, n, a, b in m.changed:
        print(f"  (참고) {seq}번 {HEADERS[n]}: 캡처마다 다름 {a} → {b}")
    found = m.problems()
    print("\n".join(["확인 필요:"] + [f"  - {p}" for p in found]) if found else "검증 통과: 합계 일치, 못 읽은 칸 없음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
