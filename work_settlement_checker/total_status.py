"""'전체 통계 비교' 오류 확인에 작업 엑셀의 상태(통계없음·통계이월 등)를 붙인다. 상태의 뜻은 ledger 에만 둔다.

처방월 M 의 상태는 입력월(정산월) M+1 의 작업 엑셀에서 읽는다. 읽기만 한다.
"""
import shutil
import tempfile
from pathlib import Path

from shared import ledger, names

EXPLAINED = (ledger.NOSTATS, ledger.CARRIED)      # 통계가 안 들어온 이유가 적힌 상태
OPEN = "미처리"


def load_books(rx_months, work_file):
    """{처방월 'YYYY-MM': 작업 엑셀의 줄들}. work_file(연, 월) → 경로 또는 None. 없거나 못 읽는 달은 빠진다."""
    books = {}
    for rx in rx_months:
        y, m = map(int, rx.split("-"))
        path = work_file(y + (m == 12), 1 if m == 12 else m + 1)
        if not path or not Path(path).is_file():
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:        # 엑셀이 열려 있어도 읽게 복사본을 연다
                copy = Path(tmp) / "w.xlsx"
                shutil.copy2(path, copy)
                books[rx] = ledger.MasterExcel(str(copy)).rows
        except Exception:
            continue
    return books


def statuses(books, hospital, rx):
    """그 병원·처방월의 [{pharma, status, note}] — 같은 제약사·상태는 한 번만."""
    rows = books.get(rx)
    if rows is None:
        return []
    y, m = map(int, rx.split("-"))
    key, out = names.hospital_key(hospital), {}
    for r in rows:
        if names.hospital_key(r["hospital"]) != key:
            continue
        one = ledger.month_status([r], r["hospital"], f"{m}월", y)
        for found in one.values():
            for status in found:
                item = out.setdefault((r["pharma"], status or OPEN), dict(pharma=r["pharma"], status=status or OPEN, note=""))
                item["note"] = item["note"] or r["note"]
    return list(out.values())


def same_company(maker, pharma):
    a, b = names.norm(maker), names.norm(pharma)
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def _explained(found):
    return any(s["status"] in EXPLAINED for s in found)


def annotate(check, books):
    """total_check.to_dict() 결과에 달별 상태를 붙인다. 이번 처방월이 통계없음·이월이면 explained, 목록 뒤로 보낸다."""
    if not check or check.get("note"):
        return check
    months = check["rx_shown"]
    check["status_ready"] = months[-1] in books
    for g in check["gone_hospitals"]:
        g["status"] = [statuses(books, g["hospital"], m) for m in months]
        g["explained"] = _explained(g["status"][-1])
        for mk in g["makers"]:
            mk["status"] = [[s for s in found if same_company(mk["name"], s["pharma"])] for found in g["status"]]
    for i in check["items"]:
        i["status"] = [[s for s in statuses(books, i["hospital"], m) if same_company(i["maker"], s["pharma"])]
                       for m in months]
        i["explained"] = i["kind"] == "missing" and _explained(i["status"][-1])
    check["gone_hospitals"].sort(key=lambda g: g["explained"])          # 순서는 유지하고 설명된 것만 뒤로
    check["items"].sort(key=lambda i: i["explained"])
    return check
