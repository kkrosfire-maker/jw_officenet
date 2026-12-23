"""할 일 비서 - 바탕화면에 사는 호랑이 식빵이 '오늘의 할 일'을 말풍선으로 알려준다.
무슨 말을 언제 할지는 brain.py, 이 파일은 캐릭터·말풍선·메뉴·설정 화면만 맡는다."""
import json
import math
import os
import random
import subprocess
import sys
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTime, QTimer, QUrl, QVariantAnimation
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton, QSystemTrayIcon, QTextEdit,
                               QTimeEdit, QVBoxLayout, QWidget)

import brain
import chat
import history

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, "data")
SETTINGS = os.path.join(DATA_DIR, "settings.json")
MEMO = os.path.join(DATA_DIR, "memo.json")
LOG = os.path.join(DATA_DIR, "error.log")
HISTORY = os.path.join(DATA_DIR, "history.json")
WIN = sys.platform == "win32"
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "JWUniusTodoSecretary"
TODO_TITLES = ("정원유니어스 프로그램 보드", "오늘의 할 일")
TURNS = 30  # 말풍선에 쌓아 두는 문답 수

GREEN, INK, SOFT, LATE, BLUE = "#0D4A32", "#1F2A24", "#5E8168", "#B3261E", "#1A5FB4"
GREEN_BUTTON = (f"QPushButton{{background:{GREEN};color:#fff;border:1px solid {GREEN};border-radius:8px;padding:4px 12px;font-size:12px;}}"
                f"QPushButton:hover{{background:#0A3A28;}}QPushButton:disabled{{background:#A9BDB2;border-color:#A9BDB2;}}")
BASE_FLAGS = Qt.FramelessWindowHint | Qt.Tool | Qt.NoDropShadowWindowHint
SIZES = (("작게", 140), ("보통", 190), ("크게", 260))
EVERY = ((0, "끔"), (30, "30분마다"), (60, "1시간마다"), (120, "2시간마다"), (180, "3시간마다"))


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def log_error(kind, value, tb):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}]\n" + "".join(traceback.format_exception(kind, value, tb)))


def open_in_claude(question):
    """Claude 앱을 켜고 질문을 넣어 보낸다. 앱이 없으면 브라우저에 채우기만 한다. 열었으면 True."""
    link = chat.app_link(question)
    if QDesktopServices.openUrl(QUrl.fromEncoded(link.encode())):
        if WIN:  # 앱이 뜨기를 기다려야 해서 따로 실행한다
            subprocess.Popen([sys.executable, os.path.join(HERE, "send_app.py"), question])
        return True
    return QDesktopServices.openUrl(QUrl.fromEncoded(link.replace("claude://", "https://", 1).encode()))


class AskBox(QTextEdit):
    """질문 입력칸. 긴 글은 아래 줄로 넘어가고 칸이 그만큼 커진다. Enter 는 보내기, Shift+Enter 는 줄바꿈."""
    MAX = 300  # 이보다 길면 칸 안에서 스크롤

    def __init__(self, width, on_send, on_grow):
        super().__init__()
        self._on_send, self._on_grow = on_send, on_grow
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setPlaceholderText("무엇이든 물어보세요…")
        self.setStyleSheet(f"QTextEdit{{border:1px solid #BFD3C7;border-radius:8px;padding:1px 4px;font-size:13px;color:{INK};background:#F7FAF8;}}"
                           f"QTextEdit:focus{{border:1px solid {GREEN};background:#fff;}}")
        self.setFixedWidth(width)
        self.ensurePolished()
        self.document().setDefaultFont(self.font())
        self.document().setTextWidth(width - 12)
        self._fit()
        self.document().documentLayout().documentSizeChanged.connect(lambda _: self._fit())  # 한글 조합 중인 글자도 센다

    def _fit(self):
        h = min(int(self.document().size().height()) + 6, self.MAX)
        if h != self.height() or self.minimumHeight() != h:
            self.setFixedHeight(h)
            self._on_grow()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            self._on_send()
        else:
            super().keyPressEvent(e)


class Bubble(QWidget):
    """말풍선. 꼬리는 늘 캐릭터 쪽을 향한다."""
    PAD, TAIL, WIDTH, CHAT_MAX = 16, 14, 310, 560  # 문답은 CHAT_MAX 까지 늘어나고 그 뒤로는 스크롤

    def __init__(self, on_open, on_later, on_check, on_ask, on_close, on_history=None):
        super().__init__(None, BASE_FLAGS | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)  # 일하던 창의 입력을 뺏지 않는다
        self._down, self._tail_x = True, 100
        self._box = QVBoxLayout(self)
        self._box.setSpacing(5)
        self._on_open, self._on_later, self._on_check = on_open, on_later, on_check
        self._on_ask, self._on_history = on_ask, on_history
        self.input = self._view = None
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        self.setFixedWidth(self.WIDTH)
        self._x = QPushButton("✕", self)  # 우상단 닫기 버튼 (레이아웃 밖에 얹는다)
        self._x.setFixedSize(22, 22)
        self._x.setCursor(Qt.PointingHandCursor)
        self._x.setFocusPolicy(Qt.NoFocus)
        self._x.setStyleSheet(f"QPushButton{{border:none;background:transparent;color:{SOFT};font-size:13px;font-weight:700;border-radius:11px;}}"
                              f"QPushButton:hover{{background:#EAF1ED;color:{GREEN};}}")
        self._x.clicked.connect(lambda: (self.hide(), on_close()))

    def _clear(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
            elif it.layout():
                self._clear(it.layout())

    def _label(self, text, css, wrap=True):
        lb = QLabel(text)
        lb.setTextFormat(Qt.PlainText)
        lb.setWordWrap(wrap)
        lb.setStyleSheet(css)
        return lb

    def say(self, msg, buttons, seconds, ask=False):
        self.hide()  # 떠 있는 채로 내용을 갈면 새 글자가 크기 계산에서 빠져 빈 말풍선이 된다
        self._clear(self._box)
        self.input = self._view = None
        inner = self.WIDTH - self.PAD * 2
        title = self._label(msg["title"], f"color:{INK};font-size:14px;font-weight:700;")
        title.setFixedWidth(inner - 18)  # 오른쪽은 ✕ 자리
        self._box.addWidget(title)
        for kind, text, tag, tid in msg["lines"]:
            color = {"late": LATE, "ahead": BLUE}.get(kind, GREEN)
            row = QHBoxLayout()
            row.setSpacing(7)
            chip = self._label(tag, f"color:{color};border:1px solid {color};border-radius:9px;padding:1px 7px;font-size:11px;", False)
            tw = chip.sizeHint().width()
            body = self._label(text, f"color:{INK};font-size:13px;")
            body.setFixedWidth(inner - tw - 7 - 25)
            row.addWidget(self._check_box(tid, body), 0, Qt.AlignTop)
            row.addWidget(body, 1, Qt.AlignTop)
            row.addWidget(chip, 0, Qt.AlignTop)
            self._box.addLayout(row)
        if msg.get("turns"):
            self._talk_view(msg["turns"], inner)
        if msg["foot"]:
            self._box.addWidget(self._label(msg["foot"], f"color:{SOFT};font-size:12px;"))
        if buttons:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.setContentsMargins(0, 5, 0, 0)
            for text, fn, main in (("할 일 열기", self._on_open, True), ("30분 뒤 다시", self._on_later, False), ("확인", None, False)):
                b = QPushButton(text)
                b.setCursor(Qt.PointingHandCursor)
                b.setFocusPolicy(Qt.NoFocus)
                bg, fg = (GREEN, "#fff") if main else ("#fff", GREEN)
                b.setStyleSheet(f"QPushButton{{background:{bg};color:{fg};border:1px solid {GREEN};border-radius:8px;padding:5px 9px;font-size:12px;}}"
                                f"QPushButton:hover{{background:{'#0A3A28' if main else '#EAF1ED'};}}")
                b.clicked.connect(lambda _=False, f=fn: (self.hide(), f and f()))
                row.addWidget(b)
            row.addStretch(1)
            self._box.addLayout(row)
        if ask:
            self.input = AskBox(inner, self._send, self._regrow)
            self._box.addWidget(self.input)
            past = QPushButton("지난 질문 보기")
            past.setCursor(Qt.PointingHandCursor)
            past.setFocusPolicy(Qt.NoFocus)
            past.setStyleSheet(f"QPushButton{{border:none;background:transparent;color:{SOFT};font-size:11px;padding:0;text-decoration:underline;}}"
                               f"QPushButton:hover{{color:{GREEN};}}")
            past.clicked.connect(lambda: (self.hide(), self._on_history()))
            self._box.addWidget(past, 0, Qt.AlignRight)
        self._timer.stop()
        if seconds:
            self._timer.start(seconds * 1000)

    def _talk_view(self, turns, width):
        """나눈 문답을 차례로 쌓아 보여준다. turns = [(질문, 답)], 답을 기다리는 중이면 답은 None.
        끌어서 골라 복사할 수도 있다."""
        view = self._view = QTextEdit()
        view.setReadOnly(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setStyleSheet(f"QTextEdit{{border:none;background:transparent;color:{INK};font-size:13px;}}")
        view.setFixedWidth(width)
        view.ensurePolished()
        view.document().setDefaultFont(view.font())
        asked, said = QTextCharFormat(), QTextCharFormat()
        asked.setForeground(QColor(GREEN))
        asked.setFontWeight(700)
        said.setForeground(QColor(INK))
        cur = QTextCursor(view.document())
        for i, (question, answer) in enumerate(turns):
            if i:
                cur.insertText("\n\n", said)
            self._last_at = cur.position()  # 새 문답이 시작하는 자리
            cur.insertText("Q. " + question, asked)
            if answer is not None:
                cur.insertText("\n" + answer, said)
        view.document().setTextWidth(width - 18)  # 스크롤 막대 자리
        self._full = min(int(view.document().size().height()) + 4, self.CHAT_MAX)
        view.setFixedHeight(self._full)
        self._box.addWidget(view)
        question, text = turns[-1]
        if text is None:
            return
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addStretch(1)
        more, copy = QPushButton("Claude로 전송"), QPushButton("복사")
        for b in (more, copy):
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.setStyleSheet(f"QPushButton{{background:#fff;color:{GREEN};border:1px solid {GREEN};border-radius:8px;padding:3px 10px;font-size:12px;}}"
                            f"QPushButton:hover{{background:#EAF1ED;}}")
            row.addWidget(b)
        more.setStyleSheet(GREEN_BUTTON)
        more.setToolTip("Claude 앱의 새 대화에 이 질문을 보냅니다")
        more.clicked.connect(lambda: open_in_claude(question) and self.hide())
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(text), copy.setText("복사됨")))
        self._box.addLayout(row)

    def _send(self):
        text = self.input.toPlainText().strip()
        if text:  # 입력칸이 처리를 마친 뒤에 말풍선을 바꾼다
            QTimer.singleShot(0, lambda: self._on_ask(text))

    def typing(self):
        return self.isVisible() and self.input is not None and bool(self.input.toPlainText())

    def focus_input(self):
        if self.input:
            self.activateWindow()
            self.input.setFocus()

    def _check_box(self, tid, body):
        """누르면 완료, 다시 누르면 취소."""
        b = QPushButton()
        b.setCheckable(True)
        b.setFixedSize(18, 18)
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.setToolTip("완료")
        b.setStyleSheet(f"QPushButton{{border:2px solid {GREEN};border-radius:9px;background:#fff;color:#fff;font-size:11px;font-weight:700;padding:0;}}"
                        f"QPushButton:hover{{background:#EAF1ED;}}QPushButton:checked{{background:{GREEN};}}")
        css = body.styleSheet()

        def clicked(on):
            if not self._on_check(tid, on):
                b.setChecked(not on)
                return
            b.setText("✓" if on else "")
            b.setToolTip("완료 취소" if on else "완료")
            body.setStyleSheet(f"color:{SOFT};font-size:13px;text-decoration:line-through;" if on else css)
            if self._timer.isActive():
                self._timer.start()  # 누르는 동안에는 닫히지 않게 시간을 다시 센다

        b.clicked.connect(clicked)
        return b

    def place(self, head, screen):
        """head = 캐릭터가 화면에서 차지하는 QRect. 위에 자리가 없으면 아래에 놓는다."""
        self._at = head, screen
        p, t = self.PAD, self.TAIL
        self._box.setContentsMargins(p, p - 3, p, p + t - 3)
        if self._view:
            self._view.setFixedHeight(self._full)
        h = self._height()
        over = h - max(head.top() - screen.top(), screen.bottom() - head.bottom())
        if self._view and over > 0:  # 화면이 낮으면 화면 안에 들어갈 만큼만 늘린다
            self._view.setFixedHeight(max(self._full - over, 80))
            h = self._height()
        self._down = head.top() - h >= screen.top()
        if not self._down:
            self._box.setContentsMargins(p, p + t - 3, p, p - 3)
        self.setFixedHeight(h)
        self._x.move(self.WIDTH - 28, 4 if self._down else t + 4)
        self._x.raise_()
        cx = head.left() + int(head.width() * .66)  # 얼굴이 있는 쪽
        x = min(max(cx - self.WIDTH // 2, screen.left() + 6), screen.right() - self.WIDTH - 6)
        y = head.top() - h if self._down else head.bottom()
        self._tail_x = min(max(cx - x, 30), self.WIDTH - 30)
        self.move(x, y)
        self.update()

    def _height(self):
        self._box.invalidate()
        self._box.activate()
        return max(self._box.sizeHint().height(), self._box.totalHeightForWidth(self.WIDTH))

    def show_latest(self):
        """마지막 질문이 위에 오게 내린다. 답이 짧으면 맨 아래가 보인다. 화면에 띄운 뒤에 부른다."""
        v = self._view
        if v:
            block = v.document().findBlock(self._last_at)
            v.verticalScrollBar().setValue(int(v.document().documentLayout().blockBoundingRect(block).top()))

    def _regrow(self):
        """입력칸 줄 수가 바뀌면 아래 끝은 그대로 두고 위로 늘린다."""
        if self.isVisible():
            self.place(*self._at)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        t, w, h, x = self.TAIL, self.width(), self.height(), self._tail_x
        body = QPainterPath()
        body.addRoundedRect(QRectF(1.5, 1.5 if self._down else t, w - 3, h - t - 1.5), 14, 14)
        tail = QPainterPath()
        y0, y1 = (h - t - 2, h - 2) if self._down else (t + 2, 2)
        tail.moveTo(x - 9, y0)
        tail.lineTo(x + 3, y1)
        tail.lineTo(x + 11, y0)
        tail.closeSubpath()
        q.setPen(QPen(QColor(GREEN), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        q.setBrush(QColor("#FFFFFF"))
        q.drawPath(body.united(tail))


class SettingsDialog(QDialog):
    def __init__(self, cfg):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("할 일 비서 설정")
        form = QFormLayout(self)
        form.setSpacing(10)
        self._slot = {}
        for key, name in (("morning", "아침 인사"), ("lunch", "점심 먹고 나서"), ("evening", "일 끝나기 전")):
            on = QCheckBox(name)
            on.setChecked(cfg[key + "_on"])
            at = QTimeEdit(QTime.fromString(cfg[key], "HH:mm"))
            at.setDisplayFormat("HH:mm")
            form.addRow(on, at)
            self._slot[key] = on, at
        self._every = QComboBox()
        for v, name in EVERY:
            self._every.addItem(name, v)
        self._every.setCurrentIndex(max(self._every.findData(cfg["every_min"]), 0))
        form.addRow("수시 알림", self._every)
        self._flags = {}
        for key, name in (("praise", "할 일을 체크하면 반응하기"), ("sound", "알림 소리"), ("weekend", "토·일에도 알리기")):
            c = QCheckBox(name)
            c.setChecked(cfg[key])
            form.addRow(c)
            self._flags[key] = c
        bb = QDialogButtonBox()
        bb.addButton("저장", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self):
        out = {"every_min": self._every.currentData()}
        for k, (on, at) in self._slot.items():
            out[k + "_on"], out[k] = on.isChecked(), at.time().toString("HH:mm")
        out.update({k: c.isChecked() for k, c in self._flags.items()})
        return out


class Pet(QWidget):
    """캐릭터 창. 숨쉬고, 눈을 깜빡이고, 말할 때 폴짝 뛴다."""

    def __init__(self, cfg, reader):
        super().__init__(None, BASE_FLAGS)
        self.cfg, self.reader = cfg, reader
        self.sched = brain.Scheduler(load_json(MEMO, {}))
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("할 일 비서")
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("클릭: 남은 일 보기·물어보기 · 끌기: 자리 옮기기 · 오른쪽 클릭: 메뉴")
        self._src = [QPixmap(os.path.join(HERE, "assets", n)) for n in ("tiger.png", "tiger_blink.png")]
        self.chat = chat.Chat(os.path.join(DATA_DIR, "chat"), self)
        self._answering = False  # 말풍선에 Claude 문답이 떠 있는지
        self._turns = []  # 켜져 있는 동안 나눈 문답 (말풍선에 쌓아 보여준다)
        self.bubble = Bubble(self.open_todo, lambda: self.later(30), self.check, self.talk, self.chat.cancel, self.open_history)
        self._history = None
        self._t0, self._hop_at, self._blink_until, self._blink_next = time.monotonic(), -9.0, 0.0, 3.0
        self._press = None
        self._wander = None
        self._pulse_at = -9.0
        self._dbl = False
        self._face = 1  # 1=오른쪽(원본 그림 방향), -1=왼쪽
        self._open_ids = None  # 직전에 미완료였던 일들
        self.apply_size()
        self.apply_top()
        self._restore_pos()

        self._frame = QTimer(self, timeout=self._tick_frame)
        self._frame.start(60)
        self._brain = QTimer(self, timeout=self._tick_brain)
        self._brain.start(3000)

    # ---- 크기·자리 ----
    def apply_size(self):
        w = self.cfg["size"]
        s = self._src[0]
        self._w, self._h = w, round(w * s.height() / s.width())
        r = self.devicePixelRatioF()
        self._img = []
        for p in self._src:
            q = p.scaled(round(self._w * r), round(self._h * r), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            q.setDevicePixelRatio(r)
            self._img.append(q)
        self._up = round(w * .24)  # 뛰어오를 자리
        self._m = 8 + round(w * .13)  # 좌우 여백: 알림 때 커져도 잘리지 않게
        self.setFixedSize(w + self._m * 2, self._h + self._up + 12)

    def apply_top(self):
        shown = self.isVisible()
        self.setWindowFlags(BASE_FLAGS | (Qt.WindowStaysOnTopHint if self.cfg["on_top"] else Qt.Widget))
        if shown:
            self.show()

    def _restore_pos(self):
        pos = self.cfg.get("pos")
        if pos:
            c = QPoint(pos[0] + self.width() // 2, pos[1] + self.height() // 2)
            if any(s.availableGeometry().contains(c) for s in QApplication.screens()):
                self.move(*pos)
                return
        a = QApplication.primaryScreen().availableGeometry()
        self.move(a.right() - self.width() - 24, a.bottom() - self.height())

    def _screen_rect(self):
        s = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        return s.availableGeometry()

    # ---- 움직임 ----
    def _tick_frame(self):
        now = time.monotonic() - self._t0
        if now > self._blink_next:
            self._blink_until, self._blink_next = now + .16, now + random.uniform(2.5, 6)
        self._frame.setInterval(16 if min(now - self._hop_at, now - self._pulse_at) < 1.5 else 60)  # 평소엔 천천히 그려 PC 부담을 줄인다
        self.update()

    def wander(self, side=0):
        """말풍선 가로 범위 안에서 움직인다. side=0 이면 왼쪽 → 오른쪽 → 가운데, -1/1 이면 그쪽 끝까지 갔다 돌아온다.
        말풍선은 가만히 둔다."""
        self._stop_wander()
        if self._press:
            return
        scr = self._screen_rect()
        if self.bubble.isVisible():
            bx = self.bubble.x()
        else:  # 말풍선이 없어도 떴을 때와 같은 폭으로 움직인다
            cx = self.x() + self._m + int((self.width() - self._m * 2) * .66)
            bx = min(max(cx - self.bubble.WIDTH // 2, scr.left() + 6), scr.right() - self.bubble.WIDTH - 6)
        home = self._home = self.x()
        lo = max(bx, scr.left())
        hi = min(bx + self.bubble.WIDTH, scr.right() + 1) - self.width()
        if side == 0 and hi - lo < 20:
            return
        far = round(self._w * .5)  # 한쪽으로 갔다 올 때 거리: 양쪽 똑같이 (말풍선 폭은 캐릭터 기준 한쪽으로 치우쳐 있다)
        left, right = max(home - far, scr.left()), min(home + far, scr.right() + 1 - self.width())
        keys = {0: [(0, home), (.25, lo), (.7, hi), (1, home)],
                -1: [(0, home), (.5, left), (1, home)],
                1: [(0, home), (.5, right), (1, home)]}[side]  # (진행 비율, 창의 x)

        def step(t):
            if self._press:
                return self._stop_wander(False)
            for (t0, x0), (t1, x1) in zip(keys, keys[1:]):
                if t <= t1:
                    k = (t - t0) / (t1 - t0)
                    nx = round(x0 + (x1 - x0) * (1 - math.cos(k * math.pi)) / 2)
                    if nx != self.x():
                        self._face = 1 if nx > self.x() else -1  # 가는 쪽을 본다
                    self.move(nx, self.y())
                    return

        a = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=3600 if side == 0 else 2000)
        a.valueChanged.connect(step)
        self._wander = a
        a.start()

    def _stop_wander(self, restore=True):
        a, self._wander = self._wander, None
        if a:
            a.stop()
            if restore and not self._press:
                self.move(self._home, self.y())  # 중간에 끊겨도 원래 자리로

    def pulse(self):
        """알림이 올 때: 두 번 커졌다 작아진다."""
        self._pulse_at = time.monotonic() - self._t0
        self._frame.setInterval(16)

    def hop(self):
        self._hop_at = time.monotonic() - self._t0
        self._frame.setInterval(16)

    def paintEvent(self, _):
        now = time.monotonic() - self._t0
        breath = math.sin(now * 2.1) * .014
        sx, sy, lift = 1 - breath * .6, 1 + breath, 0.0
        pt = now - self._pulse_at
        if 0 <= pt < 1.3:  # 두 박자: 커졌다(1.22배) 작아지고, 한 번 더 작게
            amp = 1 if pt < .65 else .6
            big = math.sin(pt % .65 / .65 * math.pi) ** .8 * .22 * amp
            sx, sy = sx * (1 + big), sy * (1 + big)
        h = now - self._hop_at
        if 0 <= h < 1.4:  # 두 번 폴짝
            k, amp = h % .7 / .7, 1 if h < .7 else .55
            if k < .18:
                a = math.sin(k / .18 * math.pi) * amp
                sx, sy = 1 + .06 * a, 1 - .11 * a
            elif k < .82:
                lift = math.sin((k - .18) / .64 * math.pi) * self._up * .8 * amp
                sx, sy = .98, 1.03
            else:
                a = math.sin((k - .82) / .18 * math.pi) * amp
                sx, sy = 1 + .05 * a, 1 - .08 * a
        q = QPainter(self)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        cx, ground = self.width() / 2, self.height() - 8.0
        f = 1 - lift / max(self._up, 1) * .35
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(60, 25, 5, int(60 * f)))
        q.drawEllipse(QPointF(cx, ground - 1), self._w * .48 * f, self._w * .035 * f)
        q.translate(cx, ground - lift)
        q.scale(sx * self._face, sy)
        q.drawPixmap(QPointF(-self._w / 2, -self._h), self._img[1 if now < self._blink_until else 0])

    # ---- 말하기 ----
    def say(self, msg, buttons=True, seconds=0, sound=False, ask=False):
        self._answering = False
        self.bubble.say(msg, buttons, seconds, ask)
        self._place_bubble()
        self.bubble.show()
        self.bubble.show_latest()
        self.bubble.raise_()
        self.raise_()
        self.pulse() if sound else self.hop()  # 알림은 커졌다 작아지고, 눌렀을 땐 폴짝
        if sound and self.cfg["sound"]:
            if WIN:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            else:
                QApplication.beep()

    def _place_bubble(self):
        # 말풍선 아래 끝을 창 맨 위(뛰어오른 머리보다 위)에 둬서 폴짝 뛰어도 겹치지 않게 한다
        self.bubble.place(self.geometry().adjusted(self._m, 0, -self._m, 0), self._screen_rect())

    def _tasks(self, now):
        self.reader.refresh()
        return self.reader.tasks(now)

    def _tick_brain(self):
        if self._press or QApplication.activeModalWidget():
            return
        # 답을 기다리거나 읽는 중, 글을 쓰는 중에는 알림으로 덮지 않고 닫힌 뒤에 알린다
        if self.chat.busy or self.bubble.typing() or (self._answering and self.bubble.isVisible()):
            return
        now = datetime.now()
        tasks = self._tasks(now)
        if not self.reader.ready:
            return
        open_ids = {t["id"] for t in tasks if not t["done_at"]}
        nice = brain.praise(self._open_ids, tasks, now) if self._open_ids else None
        self._open_ids = open_ids
        g = brain.sort_out(tasks, now)
        kind = self.sched.due(now, self.cfg, bool(g["late"] or g["left"] or g["missed"]))
        if kind:
            save_json(MEMO, self.sched.memo)
            # 정해진 알림은 직접 닫을 때까지, 수시 알림은 40초만 떠 있는다
            self.say(brain.speech(kind, tasks, now), seconds=40 if kind == "every" else 0, sound=True)
        elif nice and self.cfg["praise"] and not self.sched.is_quiet(now):
            self.say(nice, buttons=False, seconds=6)

    def ask(self):
        """캐릭터를 눌렀을 때: 늘 남은 일을 말한다. 말풍선은 ✕ 를 누를 때까지 떠 있다."""
        if self.chat.busy:  # 답을 기다리는 중이면 그 말풍선을 다시 보여준다
            return self._talking(self._question)
        now = datetime.now()
        self.say(brain.speech("ask", self._tasks(now), now), seconds=0, ask=True)
        self.bubble.focus_input()

    # ---- Claude ----
    def talk(self, question):
        """입력칸에 적은 말. 할 일을 달라면 바로 보여주고, 나머지는 Claude 에게 묻는다."""
        if chat.is_todo_request(question):
            return self.ask()
        self._question = question
        self._talking(question)
        self.chat.ask(question, self._answered)

    def _talking(self, question):
        self._say_talk(self._turns + [(question, None)], "음… 생각 중이에요 🐯")
        self._answering = True

    def _say_talk(self, turns, foot="", ask=False):
        self.say({"title": "나눈 이야기", "lines": [], "turns": turns, "foot": foot}, buttons=False, ask=ask)

    def _answered(self, ok, text):
        try:
            history.add(HISTORY, self._question, text)
        except OSError:  # 기록을 못 남겨도 답은 보여준다
            log_error(*sys.exc_info())
        if self._history and self._history.isVisible():
            self._history.reload()
        self._turns = (self._turns + [(self._question, text)])[-TURNS:]
        self._say_talk(self._turns, ask=True)
        self._answering = True
        if QApplication.activeWindow() in (self, self.bubble):  # 다른 일을 하는 중이면 입력을 뺏지 않는다
            self.bubble.focus_input()

    def open_history(self):
        """질문 기록 창. 알림을 막지 않게 따로 띄워 둔다."""
        if not self._history:
            self._history = history.HistoryDialog(HISTORY, open_in_claude, GREEN_BUTTON)
        self._history.reload()
        self._history.show()
        self._history.raise_()
        self._history.activateWindow()

    def check(self, tid, done):
        """말풍선에서 완료 체크·취소. 기록했으면 True."""
        try:
            ok = self.reader.set_done(tid, done, datetime.now())
        except OSError:
            log_error(*sys.exc_info())
            ok, why = False, "저장하지 못했어요. 잠시 뒤 다시 눌러 주세요."
        else:
            why = "할 일 앱에서 이미 지운 일이에요."
        if not ok:  # 누른 버튼이 처리를 마친 뒤에 말풍선을 바꾼다
            QTimer.singleShot(0, lambda: self.say({"title": why, "lines": [], "foot": ""}, buttons=False, seconds=5))
            return False
        if self._open_ids is not None:  # 직접 체크한 건 칭찬 말풍선으로 목록을 덮지 않는다
            (self._open_ids.discard if done else self._open_ids.add)(tid)
        if done:
            self.hop()
        return True

    def later(self, minutes):
        self.sched.again_in(datetime.now(), minutes)
        save_json(MEMO, self.sched.memo)
        name = f"{minutes}분" if minutes < 60 else f"{minutes // 60}시간"
        self.say({"title": f"네, {name} 뒤에 다시 알려드릴게요.", "lines": [], "foot": ""}, buttons=False, seconds=4)

    # ---- 메뉴 ----
    def menu(self):
        m = QMenu()
        m.addAction("남은 일 알려줘", lambda: (self.bubble.hide(), self.ask()))
        m.addAction("할 일 열기", self.open_todo)
        m.addAction("지난 질문 보기", self.open_history)
        sub = m.addMenu("나중에 다시 알려줘")
        for n, name in ((10, "10분 뒤"), (30, "30분 뒤"), (60, "1시간 뒤"), (120, "2시간 뒤")):
            sub.addAction(name, lambda n=n: self.later(n))
        self._check(m, "오늘은 조용히", self.sched.is_quiet(datetime.now()), self._set_quiet)
        m.addSeparator()
        sub = m.addMenu("크기")
        grp = QActionGroup(sub)
        for name, w in SIZES:
            a = self._check(sub, name, self.cfg["size"] == w, lambda _on, w=w: self._set_size(w))
            grp.addAction(a)
        self._check(m, "항상 앞에 보이기", self.cfg["on_top"], self._set_top)
        if WIN:
            self._check(m, "PC 켤 때 자동 실행", autostart_on(), set_autostart)
        m.addAction("설정…", self.open_settings)
        m.addSeparator()
        m.addAction("비서 종료", QApplication.quit)
        return m

    @staticmethod
    def _check(menu, name, on, fn):
        a = QAction(name, menu, checkable=True)
        a.setChecked(on)
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    def _save_cfg(self):
        save_json(SETTINGS, self.cfg)

    def _set_quiet(self, on):
        self.sched.quiet_today(datetime.now(), on)
        save_json(MEMO, self.sched.memo)
        if on:
            self.say({"title": "네, 오늘은 조용히 있을게요.", "lines": [], "foot": ""}, buttons=False, seconds=4)

    def _set_size(self, w):
        bottom, cx = self.geometry().bottom(), self.geometry().center().x()
        self.cfg["size"] = w
        self.apply_size()
        self.move(cx - self.width() // 2, bottom - self.height() + 1)
        self.cfg["pos"] = [self.x(), self.y()]
        self.bubble.hide()
        self._save_cfg()

    def _set_top(self, on):
        self.cfg["on_top"] = on
        self.apply_top()
        self._save_cfg()

    def open_settings(self):
        d = SettingsDialog(self.cfg)
        if d.exec():
            new = d.values()
            now = datetime.now()
            for s in brain.SLOTS:  # 시각을 앞으로 늦췄으면 오늘 다시 알린다. 이미 지난 시각으로 바꾼 건 내일부터
                if new[s] != self.cfg[s] or (new[s + "_on"] and not self.cfg[s + "_on"]):
                    said = self.sched.memo.setdefault("said", [])
                    future = new[s] > now.strftime("%H:%M")
                    if future and s in said:
                        said.remove(s)
                    elif not future and s not in said:
                        said.append(s)
            self.cfg.update(new)
            self._save_cfg()
            save_json(MEMO, self.sched.memo)

    def open_todo(self):
        """프로그램 보드나 할 일 창이 떠 있으면 앞으로 가져오고, 없으면 할 일 앱을 켠다."""
        folder = os.path.dirname(os.path.dirname(self.reader.path))
        if WIN:
            import ctypes
            u = ctypes.windll.user32
            u.FindWindowW.restype = ctypes.c_void_p
            for f in (u.IsIconic, u.IsWindowVisible, u.SetForegroundWindow):
                f.argtypes = [ctypes.c_void_p]
            u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
            for title in reversed(TODO_TITLES):
                hwnd = u.FindWindowW(None, title)
                if hwnd and u.IsWindowVisible(hwnd):
                    if u.IsIconic(hwnd):
                        u.ShowWindow(hwnd, 9)  # SW_RESTORE
                    u.SetForegroundWindow(hwnd)
                    return
        subprocess.Popen([sys.executable, os.path.join(folder, "app.py")], cwd=folder)

    # ---- 마우스 ----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._stop_wander()  # 가다 말았으면 제자리로 돌려놓고 시작
            self._face = -1 if e.position().x() < self.width() / 2 else 1  # 누른 쪽을 본다
            self._press = e.globalPosition().toPoint(), self.pos(), False

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press = None
            self._dbl = True
            if not self.bubble.isVisible():
                self.ask()
            self.wander()

    def mouseMoveEvent(self, e):
        if self._press:
            start, origin, moved = self._press
            d = e.globalPosition().toPoint() - start
            if moved or d.manhattanLength() > 6:
                self._press = start, origin, True
                self.move(origin + d)
                if self.bubble.isVisible():
                    self._place_bubble()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._press:
            moved, self._press = self._press[2], None
            if moved:
                self.cfg["pos"] = [self.x(), self.y()]
                self._save_cfg()
            elif self._dbl:  # 더블클릭의 두 번째 뗌은 무시
                self._dbl = False
            else:
                self.ask()
                self.wander(self._face)  # 누른 쪽으로 갔다 온다

    def contextMenuEvent(self, e):
        self.menu().exec(e.globalPos())


# ---- 윈도우 ----
def autostart_on():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return bool(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, f'"{sys.executable}" "{os.path.join(HERE, "secretary.py")}"')
        else:
            winreg.DeleteValue(k, RUN_NAME)


def already_running():
    if not WIN:
        return False
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    already_running.handle = k.CreateMutexW(None, False, "JWUnius.TodoSecretary")  # 프로그램이 켜져 있는 동안 쥐고 있는다
    return ctypes.get_last_error() == 183


def main():
    sys.excepthook = log_error
    if already_running():
        return 0
    if WIN:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JWUnius.TodoSecretary")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet('* {font-family:"Malgun Gothic","Noto Sans CJK KR",sans-serif;}')
    icon = QIcon(os.path.join(HERE, "assets", "secretary.ico"))
    app.setWindowIcon(icon)
    cfg = {**brain.DEFAULTS, **load_json(SETTINGS, {})}
    folder = brain.find_todo_dir(cfg["todo_dir"], HERE)
    while not folder:
        QMessageBox.information(None, "할 일 비서", "'오늘의 할 일' 폴더(work_daily_todo)를 골라 주세요.")
        p = QFileDialog.getExistingDirectory(None, "work_daily_todo 폴더 선택")
        if not p:
            return 0
        folder = p if brain.is_todo_dir(p) else None
    cfg["todo_dir"] = folder
    save_json(SETTINGS, cfg)

    pet = Pet(cfg, brain.TodoReader(folder))
    pet.show()
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("할 일 비서")

    def tray_click(reason):
        if reason == QSystemTrayIcon.Context:
            tray.menu = pet.menu()
            from PySide6.QtGui import QCursor
            tray.menu.popup(QCursor.pos())
        else:
            pet.ask()
    tray.activated.connect(tray_click)
    tray.show()

    def hello():  # 켜자마자 정해진 알림이 뜨면 그것으로 인사를 대신한다
        pet._tick_brain()
        if not pet.bubble.isVisible():
            pet.ask()
    QTimer.singleShot(1200, hello)
    app.pet, app.tray = pet, tray
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
