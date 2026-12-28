"""할 일 장부 - 할 일의 규칙(구역 분류·반복 루틴 갱신·완료·보관·D-day)을 한 곳에 모은 모듈.
화면(pywebview)과 파일 저장을 모르기 때문에 날짜(clock)와 저장소(store)를 바꿔 끼워 테스트할 수 있다.
할 일 앱과 비서가 같은 파일을 쓰므로, 바꿀 때는 늘 잠그고 → 새로 읽고 → 바꾸고 → 저장한다."""
import json
import os
import calendar
import time
import uuid
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta
from functools import wraps

WEEKDAY = "월화수목금토일"


def parse_day(s):
    return datetime.strptime(s[:10], "%Y-%m-%d").date()


def dday_text(gap):
    """gap = 기준일 - 마감일. +지연 / 0 당일 / -여유."""
    return f"D+{gap}" if gap > 0 else "D-0" if gap == 0 else f"D{gap}"


def due_gap(task, ref_day):
    """마감일 대비 며칠 지났는가(ref_day 는 date). 마감일이 없으면 None."""
    return (ref_day - parse_day(task["due"])).days if task.get("due") else None


# ---- 반복 규칙 ----
# "day" = 매일(평일 월~금만, 토·일은 회차가 아니다), "week:0"~"week:6" = 매주 월~일, "month:1"~"month:31" = 매월 N일(31 = 말일, 짧은 달은 마지막 날)
def _month_day(y, m, n):
    return date(y, m, min(n, calendar.monthrange(y, m)[1]))


def _rule(rule):
    """(종류, 값). 매주는 "week:0,2,4" 처럼 여러 요일을 쉼표로 이을 수 있어 값이 요일 번호 리스트다."""
    kind, _, n = rule.partition(":")
    if kind == "week":
        return kind, [int(x) for x in n.split(",")]
    return kind, int(n or 0)


def valid_rule(rule):
    try:
        kind, n = _rule(rule)
    except (AttributeError, ValueError):
        return False
    if kind == "week":
        return bool(n) and all(0 <= x <= 6 for x in n)
    return kind == "day" or (kind == "month" and 1 <= n <= 31)


def occ_on_or_before(rule, day):
    """day 이전(당일 포함) 가장 최근 회차."""
    kind, n = _rule(rule)
    if kind == "week":
        return day - timedelta(days=min((day.weekday() - x) % 7 for x in n))
    if kind == "month":
        c = _month_day(day.year, day.month, n)
        if c <= day:
            return c
        y, m = (day.year, day.month - 1) if day.month > 1 else (day.year - 1, 12)
        return _month_day(y, m, n)
    while day.weekday() >= 5:  # 매일 = 평일. 주말이면 직전 금요일
        day -= timedelta(days=1)
    return day


def occ_after(rule, day):
    """day 다음(당일 제외) 첫 회차."""
    kind, n = _rule(rule)
    if kind == "week":
        return day + timedelta(days=min((x - day.weekday()) % 7 or 7 for x in n))
    if kind == "month":
        c = _month_day(day.year, day.month, n)
        if c > day:
            return c
        y, m = (day.year, day.month + 1) if day.month < 12 else (day.year + 1, 1)
        return _month_day(y, m, n)
    day += timedelta(days=1)
    while day.weekday() >= 5:  # 매일 = 평일. 주말은 건너뛰고 월요일
        day += timedelta(days=1)
    return day


class JsonStore:
    """todos.json 한 파일에 통째로 저장한다. 쓰는 도중 꺼져도 깨지지 않게 임시 파일에 쓴 뒤 바꿔치기한다."""

    def __init__(self, path):
        self.path = path

    @contextmanager
    def lock(self, timeout=5.0):
        """다른 프로그램이 저장하는 동안 기다린다. 잠금 파일은 프로그램이 죽으면 저절로 풀린다."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path + ".lock", "a+b") as f:
            end = time.monotonic() + timeout
            while True:
                try:
                    _lock_file(f, True)
                    break
                except OSError:
                    if time.monotonic() > end:
                        raise
                    time.sleep(.05)
            try:
                yield
            finally:
                _lock_file(f, False)

    def load(self):
        """파일이 없으면 빈 목록. 잠깐 못 읽는 것(OSError)은 빈 목록으로 치지 않는다: 그대로 저장하면 기록이 지워진다."""
        try:
            with open(self.path, encoding="utf-8") as f:
                return json.load(f)["tasks"]
        except FileNotFoundError:
            return []
        except (ValueError, KeyError):  # 깨진 파일은 옆에 남겨 두고 새로 시작한다
            os.replace(self.path, f"{self.path}.broken_{datetime.now():%y%m%d_%H%M%S}")
            return []

    def save(self, tasks):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"tasks": tasks}, f, ensure_ascii=False, indent=1)
        for left in range(20, -1, -1):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:  # 다른 프로그램이 읽는 순간에는 바꿔치기가 거절된다
                if not left:
                    raise
                time.sleep(.05)


def _lock_file(f, on):
    f.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB if on else fcntl.LOCK_UN)


def _fresh(method):
    """저장소를 잠그고 최신 목록을 읽은 다음 실행한다."""
    @wraps(method)
    def run(self, *args, **kwargs):
        with self._lock():
            self._reload()
            return method(self, *args, **kwargs)
    return run


class MemoryStore:
    """테스트용 저장소."""

    def __init__(self, tasks=None):
        self.tasks = tasks or []
        self.saves = 0

    def load(self):
        return self.tasks

    def save(self, tasks):
        self.tasks = tasks
        self.saves += 1


class Ledger:
    def __init__(self, store, clock=datetime.now):
        self._store, self._clock = store, clock
        self._lock = getattr(store, "lock", nullcontext)
        with self._lock():
            self._reload()
            self._store.save(self.tasks)

    def _reload(self):
        self.tasks = self._store.load()
        for t in self.tasks:  # 완료일을 정하지 않은 일은 만든 날이 기준(D-0 부터 시작)
            t["due"] = t.get("due") or t["date"]
            if "daily" in t:  # 예전 '매일 반복' 표시를 반복 규칙으로 옮긴다
                t["repeat"] = "day" if t.pop("daily") else t.get("repeat")

    # ---- 시간 ----
    def now(self):
        return self._clock().replace(microsecond=0)

    def today(self):
        return self.now().date().isoformat()

    # ---- 변경 ----
    def _find(self, tid):
        return next((t for t in self.tasks if t["id"] == tid), None)

    def _save(self):
        self._store.save(self.tasks)

    @_fresh
    def add(self, text, parent=None, due=None, repeat=None):
        text = (text or "").strip()
        repeat = repeat if valid_rule(repeat) else None
        if text:
            first = self._first_occ(repeat) if repeat and not due else None
            self.tasks.append({"id": uuid.uuid4().hex[:10], "text": text, "date": self.today(), "created_at": self.now().isoformat(),
                               "done_at": None, "note": "", "parent": parent, "due": due or first or self.today(), "repeat": repeat})
            self._save()

    def _first_occ(self, rule):
        """오늘이 회차면 오늘, 아니면 다음 회차."""
        return occ_after(rule, self.now().date() - timedelta(days=1)).isoformat()

    @_fresh
    def set_done(self, tid, done):
        """완료(done=True) 또는 완료 취소. 이미 그 상태면 완료 시각을 바꾸지 않는다. 지워졌거나 보관된 일이면 False."""
        self._roll_routines()
        t = self._find(tid)
        if not t or t.get("archived"):
            return False
        if bool(t["done_at"]) != bool(done):
            t["done_at"] = self.now().isoformat() if done else None
            self._save()
        return True

    @_fresh
    def toggle(self, tid):
        t = self._find(tid)
        if t:
            t["done_at"] = None if t["done_at"] else self.now().isoformat()
            self._save()

    @_fresh
    def edit(self, tid, text):
        t, text = self._find(tid), (text or "").strip()
        if t and text:
            t["text"] = text
            self._save()

    @_fresh
    def set_note(self, tid, note):
        t = self._find(tid)
        if t:
            t["note"] = note
            self._save()

    @_fresh
    def set_due(self, tid, due):
        t = self._find(tid)
        if t:
            t["due"] = due or t["date"]  # 비우면 만든 날로 되돌린다
            self._save()

    @_fresh
    def set_repeat(self, tid, rule):
        """rule 이 없으면 반복을 끈다. 미완료라면 새 규칙의 첫 회차(오늘 또는 다음 회차)로 마감일을 옮긴다."""
        t = self._find(tid)
        if t:
            rule = rule if valid_rule(rule) else None
            t["repeat"] = rule
            if not t.get("done_at"):
                if rule:
                    t["due"] = self._first_occ(rule)
                elif t["due"] < self.today():
                    t["date"] = t["due"] = self.today()  # 반복을 끄면 오늘 할 일로 남긴다
            self._save()

    @_fresh
    def reorder(self, ids):
        """한 구역 안에서 끌어서 바꾼 순서(ids, 위에서 아래)를 `order` 로 적는다. 순서를 적지 않은 새 일은 그 뒤에 온다."""
        for i, tid in enumerate(ids):
            t = self._find(tid)
            if t:
                t["order"] = i
        self._save()

    @_fresh
    def remove_many(self, ids):
        ids = set(ids)
        self.tasks = [t for t in self.tasks if t["id"] not in ids]
        for t in self.tasks:
            if t.get("parent") in ids:
                t["parent"] = None
        self._save()

    @_fresh
    def archive(self, ids):
        """엑셀에 담은 완료 항목을 목록에서 치운다(기록은 남아 다음 엑셀에도 들어간다)."""
        ids = set(ids)
        for t in self.tasks:
            if t["id"] in ids and not t.get("repeat"):  # 반복 루틴은 건드리지 않는다: 보관하면 다음 회차가 되살아나지 않는다(_roll_routines 가 알아서 기록으로 넘긴다)
                t["archived"] = True
        self._save()

    # ---- 반복 루틴 ----
    def _roll_routines(self):
        """어제까지 완료한 루틴은 기록(보관)으로 남기고 다음 회차의 새 항목으로 되살린다.
        못 한 루틴은 밀린 일이 되지 않고, 다음 회차가 오면 기록 없이 그 회차로 넘어간다."""
        today_d, changed = self.now().date(), False
        today = today_d.isoformat()
        for t in list(self.tasks):
            rule = t.get("repeat")
            if not rule or t.get("archived"):
                continue
            done_day = t["done_at"][:10] if t.get("done_at") else None
            if done_day and done_day < today:
                nxt = occ_after(rule, parse_day(max(t["due"], done_day)))
                if nxt < today_d:  # 한동안 앱을 안 켰으면 지난 회차들은 건너뛴다
                    nxt = occ_on_or_before(rule, today_d)
                self.tasks.append({"id": uuid.uuid4().hex[:10], "text": t["text"], "date": nxt.isoformat(), "created_at": self.now().isoformat(),
                                   "done_at": None, "note": t.get("note", ""), "parent": None, "due": nxt.isoformat(), "repeat": rule})
                t["repeat"] = None
                t["archived"] = True
                changed = True
            elif not done_day:
                cur = occ_on_or_before(rule, today_d).isoformat()
                if cur > t["due"]:
                    t["date"] = t["due"] = cur
                    changed = True
        if changed:
            self._save()

    # ---- 화면용 ----
    @_fresh
    def view(self):
        """화면에 보일 목록. section: routine(반복 루틴) / late(밀린 일) / today(오늘) / upcoming(해야 할 일). 지난 완료분은 뺀다.
        미완료는 등록일이 아니라 마감일로 나눈다: 지남 = 밀린 일, 오늘(D-0) = 오늘, 아직(D-1 이상) = 해야 할 일.
        반복 루틴은 회차 당일에만 오늘 구역에 놓이고, 회차 전이거나 회차가 지나면 루틴 구역에 놓인다."""
        self._roll_routines()
        today = self.today()
        today_d = self.now().date()
        shown = []
        for t in self.tasks:
            if t.get("archived"):
                continue
            done_day = t["done_at"][:10] if t.get("done_at") else None
            if t.get("repeat"):  # 오늘이 회차면 오늘 구역(완료해도 그날은 그대로), 아니면 루틴 구역(D-day로 남은 날·지난 날 표시)
                sec = "today" if t["due"] == today else "routine"
            elif done_day:
                sec = "today" if done_day == today else None
            elif t["due"] < today:
                sec = "late"
            elif t["due"] > today:
                sec = "upcoming"
            else:
                sec = "today"
            if not sec:
                continue
            gap = due_gap(t, parse_day(done_day) if done_day else today_d)
            shown.append({**t, "section": sec, "late_days": (today_d - parse_day(t["date"])).days,
                          "dday": None if gap is None else {"text": dday_text(gap), "kind": "plus" if gap > 0 else "zero" if gap == 0 else "minus"}})
        return {
            "today": today,
            "label": f"{today_d.month}월 {today_d.day}일",
            "year": f"{today_d.year}년",
            "weekday": WEEKDAY[today_d.weekday()] + "요일",
            "tasks": shown,
            "now": self.now().isoformat(),
        }
