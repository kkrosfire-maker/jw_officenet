"""전체 통계 오류 확인 — 통합 파일의 가장 최근 yy.mm 시트를 담당자별로 훑는다. 확인 규칙은 이 모듈에만 둔다.

  python -X utf8 total_check.py [통합파일] [시트]

  금액(정산월 기준)
  1) 급변 담당자: 직전 정산월보다 금액이 ±30% 이상 달라진 담당자(원인 거래처·제조사 상위).

  병원·품목(처방월 기준 — 병원이 실제로 처방한 달. 품목 규칙은 '통계 비교'(compare.py) 를 병원마다 돌린 것)
  2) 빠진 병원: 최근 4개월 안에 있었는데 이번 처방월에 병원 전체가 없음.
  3) 빠진 품목: 병원은 있는데 품목만 없음. 직전 3개월 연속이면 !!.
  4) 처음 나온 품목: 그 병원 과거에 없던 품목(다른 병원이 쓰는지·단가 비교 포함).
  5) 급증·급감 품목: 직전 3개월에 모두 처방이 있고, 이번 수량이 그 평균보다 ±30% 이상 다르면서 3개월 최저~최고
     범위를 벗어나고, 금액도 3개월 평균과 10만원 이상 차이 나는 품목(달마다 오르내리는 것은 뺀다). 과거 최대를 넘으면 표시.
  빠진·새 품목은 월 규모가 10만원 이상인 것만 보인다(빠진 것은 직전 3개월 월평균, 새 것은 이번 금액).
  원인은 알 수 없다 — 누락인지 처방 변경인지 단정하는 말을 쓰지 않는다.
"""
import sys
from collections import defaultdict
from dataclasses import dataclass, field

import openpyxl

import compare
import reader
from reader import biz_number, insurance_code, month_text, number, text

THRESHOLD = 0.30                # 비교값 대비 이 비율 이상 달라지면 급변·급증감
RECENT = compare.RECENT         # 이 기간(달) 안에 있었는데 이번에 없으면 빠진 것
STREAK = compare.STREAK         # 직전 이 만큼 연속 있었으면 !!
MIN_AMOUNT = 100_000            # 병원·품목의 월 규모, 급증·급감의 금액 차이가 이 이상일 때만 보인다
SHOWN = 4                       # 화면에 달별로 보여 주는 개월 수(이번 달 포함, 통계 비교 탭과 같게)
TOP = 5                         # 급변 담당자의 원인으로 보이는 거래처·제조사 수
NO_MANAGER = "(담당자 없음)"
UNKNOWN = "(제조사 모름)"

KIND_LABEL = {"missing": "빠진 품목", "new": "처음 나온 품목", "up": "급증", "down": "급감"}


@dataclass
class Swing:
    manager: str
    before: float
    after: float
    drivers_hospital: list = field(default_factory=list)       # (이름, 직전, 이번) 변화가 큰 순
    drivers_maker: list = field(default_factory=list)
    flow: list = field(default_factory=list)                   # settle_shown 순서의 금액
    driver_flows: dict = field(default_factory=dict)           # {(drivers_… 이름, 거래처·제조사 이름): 금액 목록}

    @property
    def change(self):
        return self.after - self.before

    @property
    def percent(self):
        return None if not self.before else self.change / self.before


@dataclass
class Gone:
    """빠진 병원."""
    manager: str
    hospital: str
    average: float = 0.0
    months: int = 0                 # 직전부터 거꾸로 이어서 있었던 달 수
    alert: bool = False             # 직전 STREAK 달 연속
    flow: list = field(default_factory=list)                   # rx_shown 순서의 금액
    makers: list = field(default_factory=list)                 # (제조사, rx_shown 순서의 금액)


@dataclass
class ItemFlag:
    kind: str                       # missing | new | up | down
    manager: str
    hospital: str
    code: str
    product: str
    maker: str
    before: "float | None" = None   # 직전 처방월 수량 (급증·급감은 직전 3개월 평균)
    after: "float | None" = None    # 이번 처방월 수량
    scale: float = 0.0              # 월 규모(금액)
    alert: bool = False             # 빠진 품목: 직전 STREAK 달 연속
    note: str = ""
    flow: list = field(default_factory=list)                   # rx_shown 순서의 수량
    amounts: list = field(default_factory=list)                # rx_shown 순서의 금액
    sibling_amounts: list = field(default_factory=list)        # siblings 와 같은 순서의 (rx_shown 순서의 금액)
    change: float = 0.0                                        # 이번 처방월 금액 − 직전 처방월 금액 (급증·급감은 3개월 평균 금액)
    siblings: list = field(default_factory=list)               # 같은 병원·제조사의 같은 약 다른 용량 (품목, rx_shown 순서의 수량)
    other_strength: bool = False                               # 빠진 품목인데 이번 달에 다른 용량은 있음
    remarks: list = field(default_factory=list)                # 처방전 비고 (처방월, 글)

    @property
    def percent(self):
        return None if not self.before or self.after is None else (self.after - self.before) / self.before


@dataclass
class Check:
    sheet: str
    months: list                    # 정산월 오름차순
    rx_months: list = field(default_factory=list)              # 처방월 오름차순
    current: str = ""
    previous: str = ""
    rx_current: str = ""
    rx_previous: str = ""
    total_before: float = 0.0
    total_after: float = 0.0
    swings: list = field(default_factory=list)                 # 기준 이상 달라진 담당자
    stable: int = 0                                            # 기준 안쪽인 담당자 수
    gone_hospitals: list = field(default_factory=list)
    items: list = field(default_factory=list)                  # ItemFlag
    manager_totals: list = field(default_factory=list)         # (담당자, rx_shown 순서의 전체 금액)
    hidden: int = 0                                            # 월 규모가 작아 보이지 않은 병원·품목
    note: str = ""


def latest_sheet(names):
    months = sorted(n for n in names if len(n) == 5 and n[2] == "." and n[:2].isdigit() and n[3:].isdigit())
    return months[-1] if months else None


_WANT = {"month": "정산월", "rx": "처방월", "manager": "영업담당자", "hospital": "거래처", "biz": "사업자등록번호",
         "maker": "제조사", "code": "보험코드", "product": "제품", "amount": "금액", "price": "단가",
         "qty_out": "수량(원외)", "qty_in": "수량(원내)", "status": "처방전상태", "note": "처방전 비고"}


def load_rows(path, sheet=None):
    """통합 파일의 시트 → (시트 이름, 줄 목록 [dict]). 필요한 열만 머리글 이름으로 읽는다."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = sheet or latest_sheet(wb.sheetnames)
        if sheet is None or sheet not in wb.sheetnames:
            raise ValueError("통합 파일에 yy.mm 시트가 없습니다.")
        ws = wb[sheet]
        ws.reset_dimensions()
        rows = ws.iter_rows(values_only=True)
        return sheet, rows_of(next(rows), rows, sheet)
    finally:
        wb.close()


def rows_of(header_row, rows, sheet):
    """머리글 줄과 데이터 줄들 → 줄 목록 [dict]."""
    header = [reader._key(h) for h in header_row]
    at = {k: header.index(reader._key(v)) for k, v in _WANT.items() if reader._key(v) in header}
    for need in ("month", "rx", "manager", "hospital", "amount"):
        if need not in at:
            raise ValueError(f"'{sheet}' 시트에 '{_WANT[need]}' 열이 없습니다.")
    out = []
    for r in rows:
        get = lambda k: r[at[k]] if k in at and at[k] < len(r) else None
        month, rx, amount = month_text(get("month")), month_text(get("rx")), number(get("amount"))
        if not month or not rx or amount is None:
            continue
        out.append(dict(month=month, rx=rx, manager=text(get("manager")) or NO_MANAGER, hospital=text(get("hospital")),
                        biz=biz_number(get("biz")), maker=text(get("maker")) or UNKNOWN,
                        code=insurance_code(get("code")), product=text(get("product")), amount=amount,
                        price=number(get("price")), qty_out=number(get("qty_out")), qty_in=number(get("qty_in")),
                        status=text(get("status")), note=text(get("note"))))
    return out


def _hospital_key(r):
    return r["biz"] or "~" + r["hospital"]


def _lines(rows):
    """통계 비교(compare)가 읽는 reader.Line 으로. 사업자번호가 없으면 거래처 이름으로 구분한다."""
    return [reader.Line(row=i, rx_month=r["rx"], input_month=r["month"], hospital=r["hospital"], biz=_hospital_key(r),
                        pharma="", code=r["code"], product=r["product"], amount=r["amount"], price=r.get("price"),
                        qty_out=r.get("qty_out"), qty_in=r.get("qty_in"), status=r.get("status", ""), maker=r["maker"])
            for i, r in enumerate(rows)]


def _swings(rows, res):
    prev, cur = res.previous, res.current
    tot = defaultdict(lambda: defaultdict(float))
    for r in rows:
        if r["month"] in (prev, cur):
            tot[r["manager"]][r["month"]] += r["amount"]
    flagged = []
    for manager, by in tot.items():
        before, after = by[prev], by[cur]
        if not before and not after:
            continue
        pct = None if not before else (after - before) / abs(before)
        if pct is None or abs(pct) >= THRESHOLD:
            flagged.append(Swing(manager, before, after))
        else:
            res.stable += 1
    for sw in flagged:
        for attr, name_of in (("drivers_hospital", lambda r: r["hospital"] or r["biz"]), ("drivers_maker", lambda r: r["maker"])):
            by = defaultdict(lambda: [0.0, 0.0])
            for r in rows:
                if r["manager"] == sw.manager and r["month"] in (prev, cur):
                    by[name_of(r)][0 if r["month"] == prev else 1] += r["amount"]
            top = sorted(by.items(), key=lambda kv: -abs(kv[1][1] - kv[1][0]))[:TOP]
            setattr(sw, attr, [(n, b, a) for n, (b, a) in top if a != b])
            for n, _, _ in getattr(sw, attr):
                sw.driver_flows[(attr, n)] = [sum(r["amount"] for r in rows if r["manager"] == sw.manager
                                                  and name_of(r) == n and r["month"] == m) for m in res.months[-SHOWN:]]
        sw.flow = [sum(r["amount"] for r in rows if r["manager"] == sw.manager and r["month"] == m)
                   for m in res.months[-SHOWN:]]
    res.swings = sorted(flagged, key=lambda s: -abs(s.change))


def _gone_hospitals(rows, rx_months, res):
    cur = rx_months[-1]
    hist = rx_months[-1 - RECENT:-1]
    hosp = defaultdict(lambda: defaultdict(float))       # (담당자, 병원) → 처방월 → 금액
    name = {}
    for r in rows:
        key = (r["manager"], _hospital_key(r))
        hosp[key][r["rx"]] += r["amount"]
        name[key] = r["hospital"] or r["biz"]
    for key, by in hosp.items():
        if by.get(cur):
            continue
        had = [m for m in hist if by.get(m)]
        if not had:
            continue
        run = 0
        for m in reversed(rx_months[:-1]):
            if by.get(m):
                run += 1
            else:
                break
        avg = sum(by[m] for m in had) / len(had)
        if avg < MIN_AMOUNT:
            res.hidden += 1
            continue
        shown = rx_months[-SHOWN:]
        makers = defaultdict(lambda: defaultdict(float))
        for r in rows:
            if (r["manager"], _hospital_key(r)) == key and r["rx"] in shown:
                makers[r["maker"]][r["rx"]] += r["amount"]
        res.gone_hospitals.append(Gone(key[0], name[key], avg, run, run >= STREAK, [by.get(m, 0.0) for m in shown],
                                       sorted(((k, [v.get(m, 0.0) for m in shown]) for k, v in makers.items()),
                                              key=lambda kv: -sum(kv[1]))))
    res.gone_hospitals.sort(key=lambda g: (not g.alert, -g.average))


def _items(rows, lines, rx_months, res):
    """병원마다 통계 비교(compare)를 돌려 빠진·처음 나온 품목을, 같은 자료로 급증·급감을 찾는다."""
    cur, base = rx_months[-1], rx_months[-2]
    near = rx_months[-1 - STREAK:-1]
    manager = {}                                         # (병원, 보험코드) → 담당자, 가장 늦은 처방월 것
    for r in sorted(rows, key=lambda r: r["rx"]):
        manager[(_hospital_key(r), r["code"])] = r["manager"]
    qty, amount = defaultdict(float), defaultdict(float)
    for x in lines:
        qty[(x.biz, x.code, x.rx_month)] += (x.qty_out or 0) + (x.qty_in or 0)
        amount[(x.biz, x.code, x.rx_month)] += x.amount
    flags = []
    shown = rx_months[-SHOWN:]
    about = {}                                           # (병원, 보험코드) → (제품, 제조사), 가장 늦은 처방월 것
    for x in sorted(lines, key=lambda x: x.rx_month):
        about[(x.biz, x.code)] = (x.product, x.maker)
    remarks = defaultdict(list)
    for r in sorted(rows, key=lambda r: r["rx"]):
        pair, note = (_hospital_key(r), r["code"]), (r["rx"], r.get("note", ""))
        if note[1] and note[0] in shown and note not in remarks[pair]:
            remarks[pair].append(note)

    def flow_of(biz, code):
        return [qty.get((biz, code, m), 0.0) for m in shown]

    def siblings(biz, code):
        product, maker = about.get((biz, code), ("", ""))
        name = compare.base_name(product)
        return sorted(((p, flow_of(b, c)) for (b, c), (p, mk) in about.items()
                       if b == biz and c != code and mk == maker and name and compare.base_name(p) == name
                       and any(flow_of(b, c))), key=lambda s: s[0])

    def amounts_of(biz, code):
        return [amount.get((biz, code, m), 0.0) for m in shown]

    def add(kind, biz, item, scale, change=None, **kw):
        if scale < MIN_AMOUNT:
            res.hidden += 1
            return
        flag = ItemFlag(kind, manager.get((biz, item.code), NO_MANAGER), hospital_name[biz], item.code,
                        item.product or item.code, item.maker, scale=scale, flow=flow_of(biz, item.code),
                        change=change if change is not None
                        else amount.get((biz, item.code, cur), 0.0) - amount.get((biz, item.code, base), 0.0),
                        remarks=remarks.get((biz, item.code), []), **kw)
        flag.amounts = amounts_of(biz, item.code)
        if kind in ("missing", "new"):
            flag.siblings = siblings(biz, item.code)
            codes = {p: c for (b, c), (p, _) in about.items() if b == biz}
            flag.sibling_amounts = [amounts_of(biz, codes[p]) for p, _ in flag.siblings]
        if kind == "missing" and any(f[-1] for _, f in flag.siblings):
            flag.other_strength, flag.alert = True, False
        flags.append(flag)

    hospital_name = {x.biz: x.hospital for x in lines}
    for biz in sorted({x.biz for x in lines if x.rx_month == cur}):
        report = compare.compare(compare.from_lines(lines, biz, cur), lines, biz, cur)
        for m in report.missing:
            add("missing", biz, m, m.average, before=qty.get((biz, m.code, base), 0.0), after=0.0, alert=m.streak)
        for it in report.new_items:
            add("new", biz, it, it.amount or 0.0, after=it.qty, note=it.note)
        over = {it.code: it.note for it in report.over_max}
        for code in {c for (b, c, m) in qty if b == biz and m == cur}:
            past, after = [qty.get((biz, code, m), 0.0) for m in near], qty[(biz, code, cur)]
            if len(past) < STREAK or min(past) <= 0 or after <= 0 or min(past) <= after <= max(past):
                continue
            before = sum(past) / len(past)
            if abs(after - before) / before < THRESHOLD:
                continue
            avg = sum(amount.get((biz, code, m), 0.0) for m in near) / len(near)
            diff = amount.get((biz, code, cur), 0.0) - avg
            if abs(diff) < MIN_AMOUNT:
                res.hidden += 1
                continue
            item = compare.Item(code, "", "")
            item.product = next((x.product for x in lines if x.biz == biz and x.code == code and x.product), "")
            item.maker = next((x.maker for x in lines if x.biz == biz and x.code == code and x.maker), "")
            add("up" if after > before else "down", biz, item, max(avg, amount.get((biz, code, cur), 0.0)),
                change=diff, before=before, after=after, note=over.get(code, ""))
    # 정말 빠진 것 → 처음 나온 것 → 다른 용량이 있는 것, 급증·급감은 금액 변화가 큰 순
    group = lambda f: 2 if f.other_strength else {"missing": 0, "new": 1}.get(f.kind, 3)
    res.items = sorted(flags, key=lambda f: (group(f), not f.alert, -(abs(f.change) if group(f) == 3 else f.scale)))


def check(rows, sheet=""):
    months = sorted({r["month"] for r in rows})
    rx_months = sorted({r["rx"] for r in rows})
    res = Check(sheet, months, rx_months)
    if len(months) < 2 or len(rx_months) < 2:
        res.note = "정산월과 처방월이 각각 두 달 이상 있어야 비교할 수 있습니다."
        return res
    res.current, res.previous = months[-1], months[-2]
    res.rx_current, res.rx_previous = rx_months[-1], rx_months[-2]
    res.total_before = sum(r["amount"] for r in rows if r["month"] == res.previous)
    res.total_after = sum(r["amount"] for r in rows if r["month"] == res.current)
    _swings(rows, res)
    totals = defaultdict(lambda: defaultdict(float))
    for r in rows:
        totals[r["manager"]][r["rx"]] += r["amount"]
    res.manager_totals = sorted(((m, [by.get(x, 0.0) for x in rx_months[-SHOWN:]]) for m, by in totals.items()
                                 if any(by.get(x) for x in rx_months[-2:])), key=lambda t: -abs(t[1][-1] - t[1][-2]))
    _gone_hospitals(rows, rx_months, res)
    _items(rows, _lines(rows), rx_months, res)
    return res


def run(path, sheet=None):
    name, rows = load_rows(path, sheet)
    return check(rows, name)


def to_dict(res):
    """화면용."""
    pct = lambda p: None if p is None else round(p * 100)
    return dict(
        sheet=res.sheet, months=res.months, rx_months=res.rx_months, current=res.current, previous=res.previous,
        rx_current=res.rx_current, rx_previous=res.rx_previous, note=res.note,
        rx_shown=res.rx_months[-SHOWN:], settle_shown=res.months[-SHOWN:],
        total_before=res.total_before, total_after=res.total_after, stable=res.stable, hidden=res.hidden,
        threshold=round(THRESHOLD * 100), streak=STREAK, min_amount=MIN_AMOUNT,
        manager_totals=[dict(manager=m, flow=f) for m, f in res.manager_totals],
        swings=[dict(manager=s.manager, before=s.before, after=s.after, change=s.change, percent=pct(s.percent),
                     flow=s.flow,
                     hospitals=[dict(name=n, before=b, after=a, flow=s.driver_flows.get(("drivers_hospital", n), []))
                                for n, b, a in s.drivers_hospital],
                     makers=[dict(name=n, before=b, after=a, flow=s.driver_flows.get(("drivers_maker", n), []))
                             for n, b, a in s.drivers_maker]) for s in res.swings],
        gone_hospitals=[dict(manager=g.manager, hospital=g.hospital, average=g.average, months=g.months, alert=g.alert,
                             flow=g.flow, makers=[dict(name=n, flow=f) for n, f in g.makers])
                        for g in res.gone_hospitals],
        items=[dict(kind=f.kind, label="다른 용량 있음" if f.other_strength else KIND_LABEL[f.kind],
                    change=f.change, other_strength=f.other_strength,
                    siblings=[dict(product=p, flow=q, amounts=a) for (p, q), a in zip(f.siblings, f.sibling_amounts)],
                    amounts=f.amounts,
                    remarks=[dict(month=m, text=t) for m, t in f.remarks], manager=f.manager, hospital=f.hospital, code=f.code,
                    product=f.product, maker=f.maker, before=f.before, after=f.after, percent=pct(f.percent),
                    scale=f.scale, alert=f.alert, note=f.note, flow=f.flow) for f in res.items])


def report(res):
    if res.note:
        return res.note
    lines = [f"{res.sheet} 시트 · 정산월 {res.previous} → {res.current}: {res.total_before:,.0f}원 → {res.total_after:,.0f}원",
             f"\n[급변 ±{THRESHOLD:.0%} 이상 담당자 {len(res.swings)}명 / 기준 안쪽 {res.stable}명]"]
    for s in res.swings:
        p = "신규" if s.percent is None else f"{s.percent:+.0%}"
        lines.append(f"  {s.manager}: {s.before:,.0f} → {s.after:,.0f} ({s.change:+,.0f}원, {p})")
        lines += [f"      거래처 {n}: {b:,.0f} → {a:,.0f}" for n, b, a in s.drivers_hospital[:3]]
    lines.append(f"\n처방월 {res.rx_previous} → {res.rx_current} (월 규모 {MIN_AMOUNT:,}원 이상만, 작아서 숨김 {res.hidden}건)")
    lines.append(f"[빠진 병원 {len(res.gone_hospitals)}곳]")
    lines += [f"  {'!!' if g.alert else '  '} {g.manager} · {g.hospital} ({g.months}개월 연속, 월평균 {g.average:,.0f}원)" for g in res.gone_hospitals[:15]]
    for kind, label in KIND_LABEL.items():
        group = [f for f in res.items if f.kind == kind]
        lines.append(f"[{label} {len(group)}건]")
        for f in group[:12]:
            q = "" if f.before is None and f.after is None else f" 수량 {f.before or 0:g} → {f.after or 0:g}"
            lines.append(f"  {'!!' if f.alert else '  '} {f.manager} · {f.hospital} · {f.product} [{f.maker}]{q} (월 {f.scale:,.0f}원){' ' + f.note if f.note else ''}")
    return "\n".join(lines)


if __name__ == "__main__":
    import total_stats
    src = sys.argv[1] if len(sys.argv) > 1 else total_stats.TOTAL_FILE
    print(report(run(src, sys.argv[2] if len(sys.argv) > 2 else None)))
