"""기준 데이터(1년치 처방 통계)와 새 rawdata 의 비교·반영 — 기준 데이터를 바꾸는 규칙은 이 모듈에만 둔다.

  - 비교 단위는 (처방월, 거래처, 보험코드). 같은 단위의 줄들이 하나라도 다르면 '값 다름', 기준에 없으면 '새로 추가'.
  - 반영은 사용자가 고른 단위만: 기준의 그 줄들을 새 rawdata 의 줄들로 바꾼다.
  - 새 rawdata 에 없는 것은 지우지 않는다(일부 달·일부 거래처만 받을 수 있다).
"""
import datetime
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

import reader
from total_stats import TOTAL_DIR, _raw_table

FILE = TOTAL_DIR / "기준데이터.xlsx"
BACKUP_KEEP = 10


@dataclass
class Change:
    key: str
    kind: str                          # '값 다름' | '새로 추가' | '새 파일에 없음'
    rx_month: str
    hospital: str
    code: str
    product: str
    maker: str
    before_qty: float = 0.0
    after_qty: float = 0.0
    before_amount: float = 0.0
    after_amount: float = 0.0


@dataclass
class Diff:
    changes: list = field(default_factory=list)     # 반영할 수 있는 것
    absent: list = field(default_factory=list)      # 새 파일이 다룬 거래처·처방월인데 새 파일에 없는 것(알림만)
    problems: list = field(default_factory=list)    # 새 파일에서 못 읽은 줄 (줄 번호, 이유)


def _key(x):
    return "|".join((x.rx_month, x.biz or x.hospital, x.code or x.product))


def _groups(lines):
    out = {}
    for x in lines:
        out.setdefault(_key(x), []).append(x)
    return out


def _signature(lines):
    num = lambda v: round(v or 0, 4)
    return sorted((x.input_month, x.pharma, num(x.price), num(x.qty_out), num(x.qty_in), num(x.amount), x.status)
                  for x in lines)


def _change(key, kind, old, new):
    x = (new or old)[0]
    qty = lambda lines: sum((v.qty_out or 0) + (v.qty_in or 0) for v in lines)
    return Change(key, kind, x.rx_month, x.hospital, x.code, x.product, x.maker, qty(old), qty(new),
                  sum(v.amount for v in old), sum(v.amount for v in new))


def compare(base_path, new_path):
    new = reader.read(new_path)
    old_g, new_g = _groups(reader.read(base_path).lines), _groups(new.lines)
    diff = Diff(problems=list(new.problems))
    for key, lines in new_g.items():
        old = old_g.get(key, [])
        if not old:
            diff.changes.append(_change(key, "새로 추가", [], lines))
        elif _signature(old) != _signature(lines):
            diff.changes.append(_change(key, "값 다름", old, lines))
    covered = {(x.biz or x.hospital, x.rx_month) for x in new.lines}
    diff.absent = [_change(k, "새 파일에 없음", v, []) for k, v in old_g.items()
                   if k not in new_g and (v[0].biz or v[0].hospital, v[0].rx_month) in covered]
    diff.changes.sort(key=lambda c: (c.kind != "값 다름", c.rx_month, c.hospital, c.product))
    return diff


def _names(header):
    """머리글 → 열을 가리키는 이름. '수정자'처럼 두 번 나오는 머리글은 순번으로 가른다."""
    seen, out = {}, []
    for h in header:
        k = reader._key(h)
        seen[k] = seen.get(k, 0) + 1
        out.append((k, seen[k]))
    return out


def merge(base_path, new_path, keys, out_path):
    """기준에서 keys 에 해당하는 줄을 새 rawdata 의 줄로 바꾼 파일을 out_path 에 쓴다. 기준 파일은 건드리지 않는다."""
    keys = set(keys)
    header, body = _raw_table(base_path)
    old_rows = {x.row: _key(x) for x in reader.read(base_path).lines}
    new_header, new_body = _raw_table(new_path)
    new_rows = {x.row: _key(x) for x in reader.read(new_path).lines}
    at = {name: i for i, name in enumerate(_names(new_header))}
    columns = [at.get(name) for name in _names(header)]
    rows = [row for n, row in body if old_rows.get(n) not in keys]
    rows += [[row[i] if i is not None else None for i in columns] for n, row in new_body if new_rows.get(n) in keys]
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet("Sheet1")
    ws.append(header)
    for row in rows:
        ws.append(row)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return len(rows)


def commit(merged_path, base_path=None):
    """합친 파일을 기준 데이터로 삼는다. 바꾸기 전 기준은 백업 폴더에 남긴다."""
    base = Path(base_path or FILE)
    if base.exists():
        folder = base.parent / "백업"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%y%m%d_%H%M%S")
        shutil.copy2(base, folder / f"{base.stem}_백업_({stamp}){base.suffix}")
        for p in sorted(folder.glob(f"{base.stem}_백업_*{base.suffix}"), key=lambda p: p.name)[:-BACKUP_KEEP]:
            p.unlink()
    Path(merged_path).replace(base)
