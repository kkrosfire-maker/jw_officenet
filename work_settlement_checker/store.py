"""저장 모듈 — 월별 마감일정·이름 규칙을 %APPDATA%\\settlement_checker 에 JSON으로 보관한다.
(작업 엑셀 위치 등록 config.json 은 closing 모듈이 맡는다. 테스트는 환경변수 SETTLEMENT_CHECKER_DIR 로 폴더를 바꾼다.)
"""
import json
import os
import shutil
from pathlib import Path

from schedule import Deadline, Rules
from shared import closing, names


def data_dir():
    d = closing.registry_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(name, default):
    try:
        return json.loads((data_dir() / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(name, obj):
    p = data_dir() / name
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _month_file(year, month):
    return f"deadlines_{year % 100:02d}{month:02d}.json"


def save_source_image(year, month, src):
    """불러온 마감표 이미지를 월별로 복사해 둔다(원본을 옮기거나 지워도 '마감표 이미지 내보내기'가 되도록). 복사본 경로를 돌려준다."""
    src = Path(src)
    dst = data_dir() / f"schedule_{year % 100:02d}{month:02d}{src.suffix.lower()}"
    for old in data_dir().glob(f"schedule_{year % 100:02d}{month:02d}.*"):
        if old != dst:
            old.unlink(missing_ok=True)
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    return str(dst)


def source_image(year, month):
    """그 달 마감표 이미지 경로(복사본 우선, 없으면 가져올 때 적어 둔 원래 경로). 없으면 None."""
    for p in sorted(data_dir().glob(f"schedule_{year % 100:02d}{month:02d}.*")):
        return str(p)
    d = _read(_month_file(year, month), None)
    s = d and d.get("source")
    return s if s and Path(s).exists() else None


def save_month(year, month, deadlines, source=""):
    _write(_month_file(year, month), dict(year=year, month=month, source=source,
                                          deadlines=[d.to_json() for d in deadlines]))


def load_month(year, month):
    o = _read(_month_file(year, month), None)
    return None if o is None else [Deadline.from_json(d) for d in o.get("deadlines", [])]


def saved_months():
    out = []
    for p in sorted(data_dir().glob("deadlines_*.json")):
        o = _read(p.name, {})
        if "year" in o:
            out.append((o["year"], o["month"]))
    return out


def load_ignored(year, month):
    """'확인 필요'에서 그 달만 무시하기로 한 제약사 이름(정규화) 집합."""
    return set(_read("ignored.json", {}).get(f"{year % 100:02d}{month:02d}", []))


def set_ignored(year, month, pharma, on):
    d = _read("ignored.json", {})
    key = f"{year % 100:02d}{month:02d}"
    now = set(d.get(key, []))
    (now.add if on else now.discard)(names.norm(pharma))
    d[key] = sorted(now)
    _write("ignored.json", d)


def load_rules():
    """이름 규칙. rules.json 이 아직 없으면 시작값 + 예전 aliases.json (파일은 규칙을 처음 바꿀 때 만든다)."""
    d = _read("rules.json", None)
    return Rules.from_json(d) if d is not None else Rules.start(_read("aliases.json", {}))


def save_rules(rules):
    _write("rules.json", rules.to_json())
