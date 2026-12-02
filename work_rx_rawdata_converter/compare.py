"""이번 입력분과 과거 처방 비교 — 비교 규칙은 이 모듈에만 둔다. 입력은 캡처든 rawdata 든 같다(Entry).

  python -X utf8 compare.py <캡처.png> [캡처2.png ...] [--raw rawdata.xlsx] [--hospital 이름|사업자번호] [--month 2026-11]

  - 과거는 받은 rawdata 의 처방월 중 비교하는 처방월보다 앞선 달. 품목은 보험코드로 합친다.
  - 병원은 화면의 전월수량이 rawdata 의 어느 병원과 맞는지로 찾는다. 확실하지 않으면 고르게 한다.
  - 제약사는 제조사로 묶는다(정산처는 같은 코드도 달마다 바뀐다).
  - 누락인지 처방 변경인지는 자료만으로 알 수 없다 → 단정하는 말을 쓰지 않는다.
"""
import argparse
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import capture
import managers
import reader

RECENT = 4                      # 이 기간(달)에 한 번이라도 있었는데 이번에 없으면 '빠진 품목'
STREAK = 3                      # 직전 이 만큼 연속 있었던 것은 눈에 띄게
ALERT_AMOUNT = 100_000          # 연속이면서 월평균이 이 금액 이상이면 알림(사용자 기준)
FLOW = 10                       # 흐름으로 보여 주는 달 수
MAKER_MONTHS = 3                # 제약사별 표의 과거 달 수(이번 달까지 합해 4개월)
UNKNOWN = "(제조사 모름)"


@dataclass(frozen=True)
class Entry:
    """이번 입력분의 품목 하나(보험코드별 합)."""
    code: str
    qty: "float | None"                 # None: 수량 일부를 못 읽음
    price: "float | None" = None
    prev_qty: "float | None" = None     # 화면의 전월수량
    seqs: tuple = ()                    # 입력 화면의 순번


@dataclass
class Item:
    code: str
    product: str                        # rawdata 어디에도 없으면 ''
    maker: str
    qty: float = 0.0
    amount: float = 0.0
    flow: tuple = ()                    # report.months 순서의 과거 수량
    note: str = ""                      # 항목별 설명
    settle_manager: str = ""


@dataclass
class Missing(Item):
    average: float = 0.0                # 직전 STREAK 달 월평균 금액
    last_amount: float = 0.0            # 직전 달 금액
    streak: bool = False                # 직전 STREAK 달 연속
    alert: bool = False


@dataclass
class CodeCheck:
    missing: Missing
    candidates: list                    # [(Item, [단서])]


@dataclass
class Report:
    hospital: str
    biz: str
    month: str                          # 비교하는 처방월
    base: str                           # 비교 기준 달(rawdata 에서 가장 가까운 앞 달), 없으면 ''
    months: list                        # 흐름에 쓰는 과거 달
    manager: str = ""
    total: float = 0.0
    base_total: float = 0.0
    month_totals: list = field(default_factory=list)    # [(달, 금액, 품목 수)]
    count: int = 0
    new_items: list = field(default_factory=list)
    over_max: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    makers: list = field(default_factory=list)          # [(제조사, 기준 달 금액, 이번 금액)]
    maker_months: list = field(default_factory=list)    # 제약사별 표에 보여 줄 과거 달(이번 달은 따로)
    maker_flow: dict = field(default_factory=dict)      # {제조사: [maker_months 순서의 금액]}
    maker_items: dict = field(default_factory=dict)     # {제조사: [[제품, [maker_months 순서의 금액], 기준 달 금액, 이번 금액]]} 증감 큰 순
    settle: list = field(default_factory=list)          # 품목별 담당자 거래처만 [(담당자, 기준 달 금액, 이번 금액)]
    code_checks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    notes: list = field(default_factory=list)           # [(처방월, 제조사, 비고)] 최근 달의 처방전 비고


@dataclass(frozen=True)
class Candidate:
    biz: str
    name: str
    month: str                          # 이 병원이라면 입력 중인 처방월
    hits: int                           # 전월수량이 맞은 품목 수
    total: int


# ── 달 ─────────────────────────────────────────────────────────────────

def shift(month, by):
    y, m = map(int, month.split("-"))
    n = y * 12 + m - 1 + by
    return f"{n // 12:04d}-{n % 12 + 1:02d}"


# ── 입력 ───────────────────────────────────────────────────────────────

def from_capture(merged):
    """capture.Merged → (Entry 목록, 보험코드를 못 읽어 빠진 순번)."""
    groups, lost = defaultdict(list), []
    for r in merged.rows:
        if r.code is None:
            lost.append(r.seq)
        else:
            groups[r.code].append(r)
    out = []
    for code, rows in groups.items():
        qtys = [None if None in (r.qty_out, r.qty_in) else r.qty_out + r.qty_in for r in rows]
        first = lambda name: next((getattr(r, name) for r in rows if getattr(r, name) is not None), None)
        out.append(Entry(code, None if None in qtys else round(sum(qtys), 4), first("price"), first("prev_qty"),
                         tuple(r.seq for r in rows)))
    return out, lost


def from_lines(lines, biz, month):
    """rawdata 의 한 병원·처방월 → Entry 목록 (저장한 뒤의 자료도 같은 방법으로 비교한다)."""
    qty, price = defaultdict(float), {}
    for x in lines:
        if x.biz == biz and x.rx_month == month:
            qty[x.code] += (x.qty_out or 0) + (x.qty_in or 0)
            price[x.code] = x.price
    return [Entry(c, round(q, 4), price[c]) for c, q in qty.items()]


def _quantities(lines):
    out = defaultdict(float)
    for x in lines:
        out[(x.biz, x.rx_month, x.code)] += (x.qty_out or 0) + (x.qty_in or 0)
    return out


def identify(entries, lines, month=None):
    """전월수량이 맞는 병원 후보 — 많이 맞는 순. month(처방월)를 모르면 어느 달의 다음인지도 함께 찾는다."""
    pairs = {e.code: e.prev_qty for e in entries if e.prev_qty}
    qty = _quantities(lines)
    hits = Counter()
    for (biz, m, code), q in qty.items():
        if code in pairs and abs(pairs[code] - q) < 0.001 and (not month or m == shift(month, -1)):
            hits[(biz, m)] += 1
    names = {x.biz: x.hospital for x in sorted(lines, key=lambda x: x.rx_month)}
    best = {}
    for (biz, m), n in sorted(hits.items(), key=lambda kv: (kv[1], kv[0][1])):
        best[biz] = Candidate(biz, names[biz], shift(m, 1), n, len(pairs))     # 같은 수면 늦은 달
    return sorted(best.values(), key=lambda c: (-c.hits, c.name))


def sure(candidates):
    """혼자 앞서고 절반 이상 맞은 후보. 아니면 None(사람이 고른다)."""
    if not candidates or candidates[0].hits * 2 < candidates[0].total:
        return None
    if len(candidates) > 1 and candidates[1].hits == candidates[0].hits:
        return None
    return candidates[0]


# ── 비교 ───────────────────────────────────────────────────────────────

class _Catalog:
    """rawdata 전체에서 보험코드의 품목명·제조사·최근 단가, 앞 4자리의 제조사."""

    def __init__(self, lines):
        self.last = {}
        prefix = defaultdict(Counter)
        for x in sorted(lines, key=lambda x: (x.rx_month, x.input_month)):
            self.last[x.code] = x
            if x.code.isdigit() and x.maker:
                prefix[x.code[:4]][x.maker] += 1
        self.prefix = {k: c.most_common(1)[0][0] for k, c in prefix.items()
                       if c.most_common(1)[0][1] >= 0.9 * sum(c.values())}

    def product(self, code):
        x = self.last.get(code)
        return x.product if x else ""

    def maker(self, code):
        x = self.last.get(code)
        if x and (x.maker or x.pharma):
            return x.maker or x.pharma
        guess = self.prefix.get(code[:4]) if code.isdigit() else None
        return f"{guess}(코드로 추정)" if guess else UNKNOWN

    def group(self, code):
        return self.maker(code).replace("(코드로 추정)", "")

    def price(self, code):
        x = self.last.get(code)
        return x.price if x else None


def base_name(product):
    """함량·괄호 앞까지의 제품 이름 — '제이포지정5/160밀리그램' → '제이포지정'."""
    return re.split(r"[\d(\[_]", re.sub(r"\s", "", product))[0]


def _split(seqs):
    return len(seqs) > 1 and max(seqs) - min(seqs) + 1 != len(set(seqs))


def compare(entries, lines, biz, month, book=None):
    """입력분(Entry) 을 biz 병원의 month 앞 처방월들과 비교 → Report."""
    catalog = _Catalog(lines)                           # 이름·제조사
    past = [x for x in lines if x.rx_month < month]
    older = _Catalog(past)                              # 단가는 앞선 달 것과 견준다
    months = sorted({x.rx_month for x in past})
    mine = [x for x in past if x.biz == biz]
    names = [x.hospital for x in sorted(lines, key=lambda x: x.rx_month) if x.biz == biz]
    base = months[-1] if months else ""
    report = Report(names[-1] if names else (book.clients.get(biz, ("", ""))[0] if book else ""), biz, month, base,
                    months[-FLOW:])
    warn = report.warnings.append
    if not mine:
        warn("rawdata 에 이 병원의 과거 처방이 없습니다. 모든 품목이 '처음'으로 나옵니다.")
    if base and base != shift(month, -1):
        warn(f"rawdata 가 {base} 까지입니다. 전월({shift(month, -1)}) 대신 {base} 과 비교합니다.")

    qty, amount = defaultdict(float), defaultdict(float)
    for x in mine:
        qty[(x.code, x.rx_month)] += (x.qty_out or 0) + (x.qty_in or 0)
        amount[(x.code, x.rx_month)] += x.amount
    history = {x.code for x in mine}
    flow = lambda code: tuple(round(qty.get((code, m), 0), 4) for m in report.months)

    split_client = book is not None and biz in book.clients and book.is_split(book.clients[biz][1])
    if book is not None:
        client = book.clients.get(biz)
        report.manager = (book.split_title if split_client else client[1]) if client else ""
        if not report.manager:
            warn(f"{managers.NO_CLIENT if client is None else managers.NO_MANAGER}입니다.")

    items = {}
    for e in entries:
        known = older.price(e.code)
        price = e.price if e.price is not None else known
        item = Item(e.code, catalog.product(e.code), catalog.maker(e.code), e.qty,
                    None if e.qty is None or price is None else price * e.qty, flow(e.code))
        if split_client:
            item.settle_manager = book.by_code.get(e.code, "")
            if not item.settle_manager:
                warn(f"{managers.NO_ITEM}: {_label(item)} {e.code}")
        items[e.code] = item
        what = f"{_label(item)} {e.code}"
        if e.qty is None:
            warn(f"수량을 못 읽어 금액·비교에서 뺐습니다: {what}")
        elif price is None:
            warn(f"단가를 알 수 없어 금액에서 뺐습니다: {what}")
        elif e.price is None:
            warn(f"단가를 못 읽어 rawdata 단가 {price:,.0f} 로 계산했습니다: {what}")
        if e.price is not None and known is not None and abs(e.price - known) >= 0.001:
            warn(f"단가가 rawdata 와 다릅니다: {what} — rawdata {known:,.0f} / 화면 {e.price:,.0f}")
        if e.prev_qty is not None and base == shift(month, -1) and abs(qty.get((e.code, base), 0) - e.prev_qty) >= 0.001:
            warn(f"전월수량이 rawdata 와 다릅니다: {what} — rawdata {qty.get((e.code, base), 0):g} / 화면 {e.prev_qty:g}")

    report.count = len(items)
    report.total = sum(i.amount or 0 for i in items.values())
    for m in report.months:
        ls = [x for x in mine if x.rx_month == m]
        report.month_totals.append((m, sum(x.amount for x in ls), len({x.code for x in ls})))
    report.base_total = sum(x.amount for x in mine if x.rx_month == base)

    # 처음 나오는 품목, 과거 최대를 넘는 품목
    for code, item in items.items():
        if code not in history:
            others = {x.biz for x in past if x.code == code}
            known = older.price(code)
            price = next(e.price for e in entries if e.code == code)
            if not others:
                item.note = "rawdata 앞선 달에 쓴 곳이 없는 코드"
            else:
                same = "" if price is None else (" · 단가 일치" if abs(price - known) < 0.001 else f" · 단가 다름(rawdata {known:,.0f})")
                item.note = f"다른 병원 {len(others)}곳 사용{same}"
            report.new_items.append(item)
        elif item.qty is not None:
            top = max((qty.get((code, m), 0), m) for m in months)
            if item.qty > top[0] > 0:
                item.note = f"과거 최대 {top[0]:,g} ({top[1]})"
                report.over_max.append(item)

    # 빠진 품목
    recent, streak = months[-RECENT:], months[-STREAK:]
    for code in history - set(items):
        if not any(qty.get((code, m), 0) for m in recent):
            continue
        average = sum(amount.get((code, m), 0) for m in streak) / len(streak)
        run = len(streak) == STREAK and all(qty.get((code, m), 0) for m in streak)
        report.missing.append(Missing(
            code, catalog.product(code), catalog.maker(code), 0.0, 0.0, flow(code),
            settle_manager=book.by_code.get(code, "") if split_client else "",
            average=average, last_amount=amount.get((code, base), 0), streak=run, alert=run and average >= ALERT_AMOUNT))

    # 제약사별, 정산 담당자별
    def totals(key):
        out = defaultdict(lambda: [0.0, 0.0])
        for x in mine:
            if x.rx_month == base:
                out[key(x.code)][0] += x.amount
        for code, i in items.items():
            out[key(code)][1] += i.amount or 0
        return sorted(((k, a, b) for k, (a, b) in out.items()), key=lambda r: (-abs(r[2] - r[1]), r[0]))

    report.makers = totals(catalog.group)
    report.maker_months = months[-MAKER_MONTHS:]
    report.maker_flow = {k: [sum(x.amount for x in mine if x.rx_month == m and catalog.group(x.code) == k)
                             for m in report.maker_months] for k, _, _ in report.makers}
    # 제약사 아래 품목별 금액 — 같은 달 구성(maker_months + 이번 달)과 기준 달·이번 달 금액
    by_maker = defaultdict(dict)
    for code in {c for c, _ in amount} | set(items):
        if code in items or any(amount.get((code, m), 0) for m in report.maker_months):
            by_maker[catalog.group(code)][code] = [
                catalog.product(code) or code,
                [round(amount.get((code, m), 0)) for m in report.maker_months],
                round(amount.get((code, base), 0)) if base else 0,
                round(items[code].amount or 0) if code in items else 0]
    report.maker_items = {k: sorted(v.values(), key=lambda r: (-abs(r[3] - r[2]), r[0]))
                          for k, v in by_maker.items()}
    if split_client:
        report.settle = totals(lambda code: book.by_code.get(code, "") or "(담당 없음)")

    # 코드 선택 확인: 연속 처방이 사라졌는데 같은 제품의 다른 함량이 늘었거나 줄이 떨어져 있다
    seqs = {e.code: e.seqs for e in entries}
    for gone in report.missing:
        if not gone.streak or len(base_name(gone.product)) < 2:
            continue
        found = []
        for code, item in items.items():
            if catalog.group(code) != catalog.group(gone.code) or base_name(item.product) != base_name(gone.product):
                continue
            clues = []
            if _split(seqs[code]):
                clues.append(f"같은 코드의 줄이 떨어져 있음(순번 {', '.join(map(str, sorted(seqs[code])))})")
            before = qty.get((code, base), 0)
            if item.qty is not None and item.qty > before:
                clues.append("이 병원에 처음" if code not in history else f"수량 늘어남 {before:,g} → {item.qty:,g}")
            if clues:
                found.append((item, clues))
        if found:
            found.sort(key=lambda f: not _split(seqs[f[0].code]))
            report.code_checks.append(CodeCheck(gone, found))

    report.new_items.sort(key=lambda i: -(i.amount or 0))
    report.over_max.sort(key=lambda i: -(i.amount or 0))
    report.missing.sort(key=lambda i: (not i.alert, -i.average, i.code))
    report.code_checks.sort(key=lambda c: -c.missing.average)
    recent_notes = {(x.rx_month, x.maker or x.pharma, x.note) for x in lines
                    if x.biz == biz and x.note and x.rx_month in set(months[-STREAK:]) | {month}}
    report.notes = sorted(recent_notes, reverse=True)
    return report


# ── 글로 보여 주기 ─────────────────────────────────────────────────────

def _label(item):
    """품목은 늘 제조사와 함께."""
    return f"{item.product or '(rawdata 에 없는 품목)'} [{item.maker}]"


def _money(v):
    return "?" if v is None else f"{v:,.0f}"


def _change(before, after):
    pct = f", {(after - before) / before:+.0%}" if before else ""
    return f"{after - before:+,.0f}원{pct}"


def render(r, problems=()):
    out = [f"{r.hospital} ({r.biz}) · 처방월 {r.month} · 담당자 {r.manager or '(없음)'}"]
    if problems:
        out += ["", "!! 캡처가 다 확인되지 않았습니다 — 아래 비교(특히 '빠진 품목')가 틀릴 수 있습니다."]
        out += [f"   - {p}" for p in problems]
    out += ["", f"[합계] 이번 {_money(r.total)}원 ({r.count}품목) / {r.base or '과거 없음'} {_money(r.base_total)}원 / "
                f"{_change(r.base_total, r.total)}"]
    out.append("   월별: " + " · ".join(f"{m[5:]}월 {a:,.0f}({n})" for m, a, n in r.month_totals))
    for who, before, after in r.settle:
        out.append(f"   정산 {who}: {before:,.0f} → {after:,.0f} ({_change(before, after)})")
    qty = lambda v: "?" if v is None else f"{v:,g}"
    tag = lambda i: f" <{i.settle_manager}>" if i.settle_manager else ""
    for title, items in (("처음 나오는 품목", r.new_items), ("수량이 과거 최대를 넘는 품목", r.over_max)):
        out += ["", f"[{title} {len(items)}]"]
        out += [f" - {_label(i)}{tag(i)}  수량 {qty(i.qty)} · {_money(i.amount)}원 · {i.note}" for i in items]
    span = f"{r.months[0][5:]}~{r.months[-1][5:]}월" if r.months else ""
    out += ["", f"[빠진 품목 {len(r.missing)}] 최근 {RECENT}개월에 있었는데 이번에 없음 · 흐름은 {span} 수량 "
                f"· !! = {STREAK}개월 연속이고 월평균 {ALERT_AMOUNT:,}원 이상 · ! = {STREAK}개월 연속"]
    for i in r.missing:
        mark = "!!" if i.alert else "! " if i.streak else "- "
        out.append(f" {mark}{_label(i)}{tag(i)}  {' '.join(qty(v) for v in i.flow)} · {STREAK}개월 평균 {i.average:,.0f}원"
                   f" · {r.base[5:]}월 {i.last_amount:,.0f}원")
    out += ["", f"[제약사별 증감] {r.base} → 이번"]
    out += [f" - {name}: {before:,.0f} → {after:,.0f} ({_change(before, after)})" for name, before, after in r.makers]
    if r.code_checks:
        out += ["", f"[코드 선택 확인 {len(r.code_checks)}] 연속 처방이 없고 같은 제품의 다른 코드에 단서가 있음"]
        for c in r.code_checks:
            out.append(f" - 없음: {_label(c.missing)} {c.missing.code} (월평균 {c.missing.average:,.0f}원)")
            out += [f"     확인: {_label(i)} {i.code} — {' / '.join(clues)}" for i, clues in c.candidates]
    if r.warnings:
        out += ["", f"[대조에서 다른 것 {len(r.warnings)}]"] + [f" - {w}" for w in r.warnings]
    if r.notes:
        out += ["", "[참고: 최근 처방전 비고]"] + [f" - {m} {maker}: {note}" for m, maker, note in r.notes]
    return "\n".join(out)


def latest_raw(folder=None):
    """바탕화면의 가장 최근 `처방데이터_엑셀_*.xlsx`."""
    found = sorted(Path(folder or Path.home() / "Desktop").glob("처방데이터_엑셀_*.xlsx"), key=lambda p: p.name)
    if not found:
        raise FileNotFoundError("rawdata(처방데이터_엑셀_*.xlsx)를 찾지 못했습니다. --raw 로 알려 주세요.")
    return found[-1]


def main(argv=None):
    ap = argparse.ArgumentParser(description="통계 입력 캡처와 과거 처방 비교")
    ap.add_argument("captures", nargs="+", help="입력 화면 캡처(여러 장이면 순번으로 이어 붙인다)")
    ap.add_argument("--raw", help="받은 rawdata (기본: 바탕화면의 가장 최근 파일)")
    ap.add_argument("--hospital", help="병원 이름 일부 또는 사업자번호 (자동으로 못 찾을 때)")
    ap.add_argument("--month", help="입력 중인 처방월 YYYY-MM (캡처에 안 보일 때)")
    ap.add_argument("--master", help="담당자 기준 파일")
    a = ap.parse_args(argv)
    try:
        merged = capture.merge([capture.read(p) for p in a.captures])
        raw_path = Path(a.raw) if a.raw else latest_raw()
        lines = reader.read(raw_path).lines
        book = managers.load(a.master or managers.MASTER)
    except (OSError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1
    entries, lost = from_capture(merged)
    month = a.month or merged.rx_month
    found = identify(entries, lines, month or None)
    if a.hospital:
        everyone = {x.biz: x.hospital for x in sorted(lines, key=lambda x: x.rx_month)}
        everyone.update({b: n for b, (n, _) in book.clients.items() if b not in everyone})
        picks = [b for b, n in everyone.items() if a.hospital in n or reader.biz_number(a.hospital) == b]
        if len(picks) != 1:
            print(f"'{a.hospital}' 에 맞는 병원이 {len(picks)}곳입니다: "
                  + ", ".join(f"{everyone[b]}({b})" for b in picks), file=sys.stderr)
            return 1
        biz = picks[0]
        month = month or next((c.month for c in found if c.biz == biz), "")
    else:
        best = sure(found)
        if best is None:
            print("병원을 확실히 정하지 못했습니다. --hospital 로 골라 주세요.", file=sys.stderr)
            for c in found[:5]:
                print(f"  {c.name} ({c.biz}) {c.month}: 전월수량 {c.hits}/{c.total} 일치", file=sys.stderr)
            return 1
        biz, month = best.biz, month or best.month
    if not month:
        print("처방월을 알 수 없습니다. --month 로 알려 주세요.", file=sys.stderr)
        return 1

    hit = next((c for c in found if c.biz == biz), None)
    problems = merged.problems() + ([f"보험코드를 못 읽어 빠진 순번: {', '.join(map(str, lost))}"] if lost else [])
    print(f"rawdata: {raw_path.name} · 캡처 {len(a.captures)}장 {len(merged.rows)}줄")
    print(f"병원 판단: 전월수량 {hit.hits}/{hit.total} 일치" if hit else "병원 판단: 직접 지정(전월수량 일치 없음)")
    print("처방월: " + ("직접 지정" if a.month else "화면에서 읽음" if merged.rx_month else "전월수량으로 추정") + "\n")
    print(render(compare(entries, lines, biz, month, book), problems))
    return 0


if __name__ == "__main__":
    sys.exit(main())
