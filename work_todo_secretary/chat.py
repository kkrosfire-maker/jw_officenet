"""비서의 입 - 말풍선에 적은 질문을 Claude Code 에 창 없이 물어보고 답을 받아 온다.
이 PC 의 Claude Code 로그인을 그대로 쓴다. 할 일 목록은 보내지 않는다."""
import os
import re
import shutil
from datetime import datetime
from urllib.parse import quote

from PySide6.QtCore import QObject, QProcess, QTimer

MODEL = "haiku"       # 말풍선 답은 빠른 게 먼저
KEEP = 6              # 이어서 대화할 때 같이 보내는 지난 문답 수
TIMEOUT = 90          # 초
WEEKDAYS = "월화수목금토일"


def is_todo_request(text):
    """'오늘 할 일 보여줘' 처럼 할 일 말풍선을 달라는 말인지. Claude 는 목록을 모르니 직접 보여준다."""
    t = re.sub(r"\s+", "", text)
    return bool(re.fullmatch(r"(오늘)?(의)?(할일|남은일)(목록)?(좀)?(다시)?(보여(줘|주세요)?|알려(줘|주세요)?|뭐(야|지|있어)?)?[?!.~]*", t))


def clean(text):
    """말풍선에 안 어울리는 출처 목록·링크 주소·마크다운 표시를 걷어낸다."""
    text = re.split(r"\n\s*(?:\*\*)?(?:출처|참고|Sources?)(?:\*\*)?\s*:", text)[0]
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^)\s]+\)", r"\1", text)
    return text.replace("**", "").strip()


def app_link(question):
    """Claude 데스크톱 앱의 새 대화 입력칸에 질문을 채워 여는 주소."""
    return "claude://claude.ai/new?q=" + quote(question, safe="")


def system_prompt(now):
    return ("너는 사용자의 바탕화면에 사는 호랑이 식빵 비서야. 답은 작은 말풍선에 그대로 보여진다. "
            "한국어로 짧고 다정하게, 보통 두세 문장으로 답해. 마크다운 기호(**, #, 표)와 출처 목록·링크 주소는 쓰지 마. "
            "날씨·뉴스·가격처럼 지금의 정보가 필요하면 웹 검색을 하고, 검색 결과가 옛날 것이면 검색어에 오늘 날짜를 넣어 다시 찾아. 확인하지 못한 것은 지어내지 마. "
            f"지금은 {now:%Y-%m-%d} {WEEKDAYS[now.weekday()]}요일 {now:%H:%M} 이야.")


def build_prompt(history, question):
    if not history:
        return question
    past = "\n".join(f"사용자: {q}\n비서: {a}" for q, a in history[-KEEP:])
    return f"<지난 대화>\n{past}\n</지난 대화>\n\n이어지는 질문: {question}"


def arguments(now):
    # safe-mode: 이 PC 의 CLAUDE.md·훅·플러그인을 빼고 가볍게 부른다. 도구는 웹 검색만 열어 파일은 못 건드린다
    return ["-p", "--safe-mode", "--strict-mcp-config", "--no-session-persistence", "--model", MODEL,
            "--tools", "WebSearch", "--allowedTools", "WebSearch", "--system-prompt", system_prompt(now)]


def find_claude():
    p = shutil.which("claude")
    if p:
        return p
    p = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe" if os.name == "nt" else "claude")
    return p if os.path.isfile(p) else None


class Chat(QObject):
    """한 번에 한 질문. 끝나면 done(성공 여부, 글) 을 부른다."""

    def __init__(self, workdir, parent=None, program=None):
        super().__init__(parent)
        self.workdir, self.program = workdir, program
        self.history = []  # 비서를 끄면 잊는다
        self._proc = None
        self._timer = QTimer(self, singleShot=True, timeout=self._timeout)

    @property
    def busy(self):
        return self._proc is not None

    def ask(self, question, done):
        self.cancel()
        program = self.program or find_claude()
        if not program:
            return done(False, "이 PC 에서 Claude Code 를 찾지 못했어요.")
        os.makedirs(self.workdir, exist_ok=True)
        p = self._proc = QProcess(self)
        p.setWorkingDirectory(self.workdir)
        self._question, self._done = question, done
        p.finished.connect(lambda code, _status: self._finished(p, code))
        p.errorOccurred.connect(lambda e: e == QProcess.FailedToStart and self._finished(p, -1))
        p.start(program, arguments(datetime.now()))
        if self._proc is p:
            p.write(build_prompt(self.history, question).encode("utf-8"))
            p.closeWriteChannel()
            self._timer.start(TIMEOUT * 1000)

    def cancel(self):
        p, self._proc = self._proc, None
        self._timer.stop()
        if p:
            p.kill()
            p.deleteLater()

    def _timeout(self):
        done = self._done
        self.cancel()
        done(False, "답이 너무 오래 걸려서 그만뒀어요. 다시 물어봐 주세요.")

    def _finished(self, p, code):
        if p is not self._proc:  # 취소한 질문
            return
        self._proc = None
        self._timer.stop()
        out = bytes(p.readAllStandardOutput()).decode("utf-8", "replace").strip()
        err = bytes(p.readAllStandardError()).decode("utf-8", "replace").strip()
        p.deleteLater()
        out = clean(out)
        if code == 0 and out:
            self.history = (self.history + [(self._question, out)])[-KEEP:]
            self._done(True, out)
        else:
            self._done(False, "답을 가져오지 못했어요.\n" + (err or out or "Claude Code 를 실행하지 못했어요.")[-300:])
