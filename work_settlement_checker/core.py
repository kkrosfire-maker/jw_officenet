"""화면에 보여줄 내용 계산 — 마감일정 × 엑셀 줄 → 날짜별 (담당자·병원·제약사) 목록·요약·달력 칸.

순수 로직(창·파일 없음): 시험은 tests/ 에서 한다.
"""
import calendar
import datetime as dt
import math
from collections import OrderedDict, defaultdict

import schedule
from shared import ledger, names


def build_view(year, month, deadlines, rows, rules, today, ignored=()):
    book = names.NameBook.from_names([r.pharma for r in rows])
    groups = defaultdict(OrderedDict)         # 정규화 제약사 → {(담당자,병원): [줄들]}
    for r in rows:
        groups[names.norm(r.pharma)].setdefault((r.manager, r.hospital), []).append(r)

    items, unlinked, linked = [], [], set()
    sheet = []                                # 작업 엑셀 줄이 없을 때: 마감표에서 읽은 제약사를 그대로 보여준다
    seen = set()
    notices = [dict(day=d.day, text=d.name) for d in deadlines if d.notice]
    for ln in schedule.link(deadlines, book, rules):
        d = ln.deadline
        date = dt.date(year, month, d.day).isoformat()
        if not rows:
            e = dict(date=date, day=d.day, name=ln.name, hour=d.hour)
            if not ln.ignored and e not in sheet:
                sheet.append(e)
            continue
        if not ln.targets:
            if not ln.ignored:
                unlinked.append(dict(day=d.day, name=ln.name, hour=d.hour, garbled=schedule.looks_garbled(ln.name)))
            continue
        for pharma, how in ln.targets:
            k = names.norm(pharma)
            linked.add(k)
            if (d.day, k) in seen:
                continue
            seen.add((d.day, k))
            for (mgr, hosp), rs in groups[k].items():
                done_n = sum(1 for r in rs if r.done)
                items.append(dict(date=date, day=d.day, hour=d.hour, pharma=pharma,
                                  raw=ln.name if how == "follow" else d.name, how=how,
                                  manager=mgr, hospital=hosp, total=len(rs), done_n=done_n,
                                  carried_n=sum(1 for r in rs if r.status == ledger.CARRIED),
                                  done=done_n == len(rs)))
    items.sort(key=lambda i: (i["date"], 99 if i["hour"] is None else i["hour"], i["pharma"], i["manager"], i["hospital"]))

    missing = []
    for k, display in book.latest.items():
        if k in linked:
            continue
        pend = sum(1 for rs in groups[k].values() for r in rs if not r.done)
        missing.append(dict(pharma=display, pending=pend, hospitals=len(groups[k]), ignored=k in ignored))
    missing.sort(key=lambda m: (-m["pending"], m["pharma"]))

    t = today.isoformat()
    pend_items = [i for i in items if not i["done"]]
    summary = dict(
        total=len(items), done=len(items) - len(pend_items), pending=len(pend_items),
        overdue=sum(1 for i in pend_items if i["date"] < t),
        today=sum(1 for i in pend_items if i["date"] == t),
    )
    sheet.sort(key=lambda e: (e["day"], 99 if e["hour"] is None else e["hour"]))
    first_day = min((d.day for d in deadlines), default=None)
    last_day = max((d.day for d in deadlines), default=None)
    managers = sorted({i["manager"] for i in items})
    return dict(year=year, month=month, today=t, items=items, sheet=sheet, first_day=first_day, last_day=last_day,
                unlinked=unlinked, notices=notices,
                missing=missing, summary=summary, managers=managers,
                pharmas=sorted(book.latest.values(), key=names.sort_key),
                calendar={m: month_calendar(year, month, items, sheet, first_day, last_day, t, m)
                          for m in [""] + managers})                        # ""  = 담당자 전체


def _short(pharma):
    return pharma.replace("(주)", "", 1)


def _korean_order(text):
    """가나다순: 기호·숫자 → 한글 → 영문."""
    return [(1 if "가" <= c <= "힣" else 2 if c.isalpha() else 0, c.lower()) for c in text.strip()]


def month_calendar(year, month, items, sheet, first_day, last_day, today, manager=""):
    """달력 한 장 {weekend: 토·일 칸을 두는가, cells: [칸 또는 None(이번 달이 아닌 칸)]} — 왼쪽 위부터 순서대로.

    마지막 마감이 든 주까지만 만든다. 주말에 마감이 있을 때만 토·일 칸이 있다.
    칸: 완료/전체 수, 담당자별 미처리(많은 순), 제약사 줄(미처리 먼저 → 마감 시각 → 이름), 엑셀이 없을 때의 마감표 이름."""
    offset = (dt.date(year, month, 1).weekday() + 1) % 7                 # 1일의 요일 (일요일=0)
    length = calendar.monthrange(year, month)[1]
    weekend = any(dt.date(year, month, i["day"]).weekday() >= 5 for i in items)
    cells = []
    for c in range(math.ceil((offset + (last_day or length)) / 7) * 7):
        dow, day = c % 7, c - offset + 1
        if not weekend and dow in (0, 6):
            continue
        if not 1 <= day <= length:
            cells.append(None)
            continue
        date = dt.date(year, month, day).isoformat()
        here = [i for i in items if i["date"] == date and (not manager or i["manager"] == manager)]
        left = [i for i in here if not i["done"]]
        late = date < today
        by_manager, by_pharma = OrderedDict(), OrderedDict()
        for i in left:
            by_manager[i["manager"]] = by_manager.get(i["manager"], 0) + 1
        for i in here:
            p = by_pharma.setdefault(i["pharma"], dict(name=i["pharma"], short=_short(i["pharma"]).strip(),
                                                       hour=i["hour"], left=0, late=False))
            if not i["done"]:
                p["left"] += 1
                p["late"] = late
        cells.append(dict(
            day=day, date=date, dow=dow, today=date == today, late=late, start=day == first_day, end=day == last_day,
            total=len(here), done=len(here) - len(left), pending=len(left),
            managers=sorted(by_manager.items(), key=lambda kv: -kv[1]),
            pharmas=sorted(by_pharma.values(), key=lambda p: (not p["left"], 99 if p["hour"] is None else p["hour"],
                                                              _korean_order(_short(p["name"])))),
            sheet=[dict(name=e["name"], hour=e["hour"]) for e in sheet if e["date"] == date]))
    return dict(weekend=weekend, cells=cells)
