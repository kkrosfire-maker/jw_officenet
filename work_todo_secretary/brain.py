"""비서의 머리 - '오늘의 할 일' 기록을 읽어 언제, 무슨 말을 할지 정한다. 화면(Qt)을 모른다.
쓰는 것은 완료 체크뿐이고, 그것도 할 일 앱의 ledger.py 를 거친다. 구역·반복 규칙도 ledger.py 를 그대로 빌려 쓴다."""
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timedelta

DEFAULTS = {
    "todo_dir": "",
    "morning_on": True, "morning": "09:20",
    "lunch_on": True, "lunch": "13:00",
    "evening_on": True, "evening": "17:30",
    "every_min": 120,       # 수시 알림 간격(분). 0 = 끔
    "weekend": False,       # 토·일에도 알릴지
    "praise": True,         # 완료 체크하면 반응
    "sound": True,
    "on_top": True,
    "size": 190,
    "pos": None,
}
SLOTS = ("morning", "lunch", "evening")
MAX_LINES = 5


# ---- 할 일 앱 읽기 ----
def is_todo_dir(path):
    return bool(path) and os.path.isfile(os.path.join(path, "ledger.py"))


def find_todo_dir(saved, here):
    home = os.path.expanduser("~")
    for p in (saved, os.path.join(here, "..", "work_daily_todo"),
              os.path.join(home, "Desktop", "workspace", "work_daily_todo"),
              os.path.join(home, "OneDrive", "Desktop", "workspace", "work_daily_todo")):
        if is_todo_dir(p):
            return os.path.normpath(p)
    return None


class _ReadOnlyStore:
    """Ledger 에 끼우는 저장소. 저장 요청을 받아도 아무것도 하지 않는다."""

    def __init__(self, tasks):
        self._tasks = tasks

    def load(self):
        return self._tasks

    def save(self, tasks):
        pass


class TodoReader:
    def __init__(self, todo_dir):
        self.path = os.path.join(todo_dir, "data", "todos.json")
        sys.dont_write_bytecode = True  # 할 일 앱 폴더에 __pycache__ 도 남기지 않는다
        spec = importlib.util.spec_from_file_location("todo_ledger", os.path.join(todo_dir, "ledger.py"))
        self._mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self._mod)
        self._stamp, self._raw = None, None

    def refresh(self):
        """파일이 바뀌었으면 다시 읽는다. 막 저장된 직후에는 앱의 저장과 부딪히지 않게 1초 기다린다."""
        try:
            m = os.stat(self.path).st_mtime
            if m == self._stamp or 0 <= time.time() - m < 1:
                return
            with open(self.path, "rb") as f:
                raw = f.read()
            json.loads(raw)["tasks"]
            self._stamp, self._raw = m, raw
        except (OSError, ValueError, KeyError):
            pass  # 다음 번에 다시 읽는다

    def set_done(self, tid, done, now):
        """완료 체크·취소를 기록한다. 지워진 일이면 False, 저장하지 못하면 OSError."""
        ok = self._mod.Ledger(self._mod.JsonStore(self.path), clock=lambda: now).set_done(tid, done)
        with open(self.path, "rb") as f:  # 방금 쓴 내용은 1초를 기다리지 않고 바로 반영한다
            self._raw = f.read()
        self._stamp = os.stat(self.path).st_mtime
        return ok

    @property
    def ready(self):
        return self._raw is not None

    def tasks(self, now):
        """할 일 앱 화면에 보이는 것과 같은 목록."""
        if self._raw is None:
            return []
        rows = json.loads(self._raw)["tasks"]
        return self._mod.Ledger(_ReadOnlyStore(rows), clock=lambda: now).view()["tasks"]


def sort_out(tasks, now):
    """말하기 좋게 나눈다."""
    today = now.date().isoformat()
    soon = (now.date() + timedelta(days=3)).isoformat()
    todo = [t for t in tasks if not t["done_at"]]
    order = lambda t: (t["due"], t.get("order", 10**9))
    late = sorted((t for t in todo if t["section"] == "late"), key=order)
    left = sorted((t for t in todo if t["section"] == "today"), key=order)
    missed = sorted((t for t in todo if t["section"] == "routine" and t["due"] < today), key=order)  # 회차를 넘긴 루틴
    ahead = sorted((t for t in todo if today < t["due"] <= soon and t.get("repeat") != "day"), key=order)
    done = [t for t in tasks if t["done_at"] and t["done_at"][:10] == today]
    return {"late": late, "left": left, "missed": missed, "ahead": ahead, "done": done}


# ---- 할 말 만들기 ----
def _days(t, now):
    return (datetime.fromisoformat(t["due"]).date() - now.date()).days


def _lines(g, now, ahead_days):
    rows = [("late", t["text"], f"{-_days(t, now)}일 밀림", t["id"]) for t in g["late"]]
    rows += [("today", t["text"], "오늘", t["id"]) for t in g["left"]]
    rows += [("today", t["text"], "지난 회차", t["id"]) for t in g["missed"]]
    rows += [("ahead", t["text"], "내일" if _days(t, now) == 1 else f"{_days(t, now)}일 뒤", t["id"])
             for t in g["ahead"] if _days(t, now) <= ahead_days]
    more = len(rows) - MAX_LINES
    return rows[:MAX_LINES], (f"외 {more}건이 더 있어요" if more > 0 else "")


def speech(kind, tasks, now):
    """kind: morning / lunch / evening / every / ask(직접 물어봄) / again(다시 알림).
    {"title", "lines": [(종류, 할 일, 꼬리표, id)], "foot"} 를 돌려준다."""
    g = sort_out(tasks, now)
    late, left, done = len(g["late"]), len(g["left"]) + len(g["missed"]), len(g["done"])
    n = late + left
    rows, foot = _lines(g, now, {"morning": 3, "ask": 3, "evening": 1}.get(kind, 0))
    first = (g["late"] + g["left"] + g["missed"] + [None])[0]
    if kind == "morning":
        title = f"좋은 아침이에요! 오늘 할 일은 {n}건이에요." if n else "좋은 아침이에요! 오늘 등록된 할 일은 없어요."
        if late:
            title += f" 밀린 일 {late}건부터 하면 좋겠어요."
    elif kind == "lunch":
        title = f"점심 맛있게 드셨어요? 오후에 할 일이 {n}건 남았어요." if n else "점심 맛있게 드셨어요? 오늘 일은 다 끝났어요!"
    elif kind == "evening":
        if n:
            title = f"마무리할 시간이에요. 오늘 {done}건 끝냈고 {n}건 남았어요."
        else:
            title = f"오늘 {done}건 모두 끝냈어요. 수고하셨어요!" if done else "마무리할 시간이에요. 오늘도 수고하셨어요!"
    elif kind == "every" and first:
        title = f"잠깐만요! '{first['text']}' 아직이에요." + (f" 모두 {n}건 남았어요." if n > 1 else "")
    elif n:
        title = f"{'다시 알려드려요. ' if kind == 'again' else ''}지금 {n}건 남았어요."
    else:
        title = "지금 남은 일이 없어요. 잘하고 계세요!"
    return {"title": title, "lines": rows, "foot": foot}


def praise(before, tasks, now):
    """직전에 미완료였다가 지금 완료된 일이 있으면 한마디. before = 직전 미완료 id 모음."""
    hit = [t for t in tasks if t["done_at"] and t["id"] in before]
    if not hit:
        return None
    g = sort_out(tasks, now)
    n = len(g["late"]) + len(g["left"]) + len(g["missed"])
    what = f"'{hit[0]['text']}' 완료!" if len(hit) == 1 else f"{len(hit)}건 완료!"
    return {"title": f"{what} " + (f"이제 {n}건 남았어요." if n else "오늘 할 일을 다 끝냈어요!"), "lines": [], "foot": ""}


# ---- 언제 말할지 ----
def _at(now, hhmm):
    h, m = hhmm.split(":")
    return now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)


class Scheduler:
    """정한 시각이 지나면 그 알림을 하루 한 번 내보낸다. PC 를 늦게 켜서 여러 개가 지났으면 가장 최근 것만 말한다."""

    def __init__(self, memo=None):
        self.memo = memo if memo is not None else {}  # {"day", "said": [...], "last": iso, "quiet": day, "again": iso}

    def _day(self, now):
        d = now.date().isoformat()
        if self.memo.get("day") != d:
            self.memo.update(day=d, said=[], last=None, again=None)
        return d

    def quiet_today(self, now, on=True):
        self.memo["quiet"] = now.date().isoformat() if on else None

    def is_quiet(self, now):
        return self.memo.get("quiet") == now.date().isoformat()

    def again_in(self, now, minutes):
        self._day(now)
        self.memo["again"] = (now + timedelta(minutes=minutes)).isoformat()

    def due(self, now, cfg, has_left):
        """지금 말할 알림 종류. 없으면 None."""
        today = self._day(now)
        if self.memo.get("again") and now.isoformat() >= self.memo["again"]:  # 직접 부탁한 알림은 조용히·주말이어도 지킨다
            self.memo.update(again=None, last=now.isoformat())
            return "again"
        if self.memo.get("quiet") == today or (now.weekday() >= 5 and not cfg["weekend"]):
            return None
        on = sorted((_at(now, cfg[s]), s) for s in SLOTS if cfg[s + "_on"])
        passed = [s for t, s in on if t <= now]
        new = [s for s in passed if s not in self.memo["said"]]
        if new:
            self.memo["said"] += new
            if passed[-1] in new:
                self.memo["last"] = now.isoformat()
                return passed[-1]
        if cfg["every_min"] and has_left:
            start, end = _at(now, cfg["morning"]), _at(now, cfg["evening"])
            base = datetime.fromisoformat(self.memo["last"]) if self.memo.get("last") else start
            nxt = [t for t, s in on if t > now]
            near = nxt and nxt[0] - now < timedelta(minutes=40)  # 곧 정해진 알림이 있으면 기다린다
            if start <= now < end and not near and now - base >= timedelta(minutes=cfg["every_min"]):
                self.memo["last"] = now.isoformat()
                return "every"
        return None
