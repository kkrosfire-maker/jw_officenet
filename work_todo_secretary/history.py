"""질문 기록 - data/history.json 에 남기고, 창에서 지난 답을 보거나 Claude 로 다시 전송한다."""
import json
import os
import time
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QListWidget, QMessageBox, QPushButton, QTextEdit,
                               QVBoxLayout)

KEEP = 300


def load(path):
    """오래된 것부터 [{"at", "q", "a"}]."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    for left in range(9, -1, -1):
        try:
            return os.replace(path + ".tmp", path)
        except PermissionError:  # 백신 등이 파일을 잠깐 잡고 있으면 다시 시도한다
            if not left:
                raise
            time.sleep(.05)


def add(path, question, answer, now=None):
    at = f"{now or datetime.now():%Y-%m-%d %H:%M}"
    _save(path, (load(path) + [{"at": at, "q": question, "a": answer}])[-KEEP:])


class HistoryDialog(QDialog):
    def __init__(self, path, on_send, button_css):
        super().__init__(None, Qt.WindowStaysOnTopHint)
        self.setWindowTitle("질문 기록")
        self.resize(460, 520)
        self._path, self._on_send = path, on_send
        box = QVBoxLayout(self)
        self._list = QListWidget()
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setStyleSheet("QListWidget::item{padding:5px 4px;}QListWidget::item:selected{background:#DCEBE3;color:#1F2A24;}")
        self._view = QTextEdit()
        self._view.setReadOnly(True)
        box.addWidget(self._list, 1)
        box.addWidget(self._view, 1)
        row = QHBoxLayout()
        clear, copy, self._send = QPushButton("기록 모두 지우기"), QPushButton("답 복사"), QPushButton("Claude로 전송")
        self._copy = copy
        self._send.setStyleSheet(button_css)
        for b in (clear, copy, self._send):
            b.setAutoDefault(False)
        row.addWidget(clear)
        row.addStretch(1)
        row.addWidget(copy)
        row.addWidget(self._send)
        box.addLayout(row)
        self._list.currentRowChanged.connect(self._show)
        self._send.clicked.connect(lambda: self._row() and self._on_send(self._row()["q"]))
        copy.clicked.connect(lambda: self._row() and QApplication.clipboard().setText(self._row()["a"]))
        clear.clicked.connect(self._clear)
        self.reload()

    def reload(self):
        """최근 질문이 맨 위."""
        self._rows = load(self._path)[::-1]
        self._list.clear()
        for r in self._rows:
            q = " ".join(r["q"].split())
            self._list.addItem(f"{r['at'][5:]}   {q if len(q) <= 40 else q[:40] + '…'}")
        self._list.setCurrentRow(0)
        self._show(self._list.currentRow())

    def _row(self):
        i = self._list.currentRow()
        return self._rows[i] if 0 <= i < len(self._rows) else None

    def _show(self, _):
        r = self._row()
        self._view.setPlainText(f"[질문]  {r['at']}\n{r['q']}\n\n[답]\n{r['a']}" if r else "아직 질문한 기록이 없어요.")
        for b in (self._send, self._copy):
            b.setEnabled(bool(r))

    def _clear(self):
        if QMessageBox.question(self, "질문 기록", "기록을 모두 지울까요? 되돌릴 수 없어요.") == QMessageBox.Yes:
            _save(self._path, [])
            self.reload()
