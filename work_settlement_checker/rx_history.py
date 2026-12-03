"""'통계 비교' 결과 기록 — 비교가 끝날 때마다 그 결과 화면을 파일로 남기고, 나중에 그대로 불러 본다.

저장 위치: 정산알림.exe 가 있는 폴더 옆 '통계비교_기록' (소스로 실행하면 이 파일이 있는 폴더). 병원·처방월마다 파일 하나,
같은 병원·같은 처방월을 다시 비교해 결과가 달라지면 그 파일을 새 결과로 바꾼다. 결과가 같으면 건드리지 않는다.
테스트는 환경변수 SETTLEMENT_CHECKER_RX_HISTORY 로 폴더를 바꾼다.
"""
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

FOLDER = "통계비교_기록"


def history_dir():
    env = os.environ.get("SETTLEMENT_CHECKER_RX_HISTORY")
    if env:
        return Path(env)
    isolated = os.environ.get("SETTLEMENT_CHECKER_DIR")      # 시험이 데이터 폴더를 바꿨다면 기록도 그 안에 둔다(실제 폴더를 건드리지 않게)
    if isolated:
        return Path(isolated) / FOLDER
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    return base / FOLDER


def _safe(text):
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(text)).strip("_") or "병원"


def _name(report):
    return f"{report['month']}_{_safe(report['hospital'])}_{_safe(report['biz'])}"


def save(state, now=None):
    """결과(state)에 비교 보고가 있으면 기록한다. 기록한 id, 안 남겼으면 None."""
    report = (state or {}).get("report")
    if not report or not report.get("month") or not report.get("biz"):
        return None
    folder = history_dir()
    ident = _name(report)
    path = folder / f"{ident}.json"
    if path.is_file():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if old.get("state", {}).get("report") == json.loads(json.dumps(report)):
                return ident                      # 결과가 그대로면 그대로 둔다(저장 시각도 유지)
        except (OSError, ValueError):
            pass
    folder.mkdir(parents=True, exist_ok=True)
    record = dict(id=ident, saved_at=(now or datetime.now()).strftime("%Y-%m-%d %H:%M"),
                  hospital=report["hospital"], month=report["month"], manager=report.get("manager", ""),
                  total=report.get("total", 0), base_total=report.get("base_total", 0), base=report.get("base", ""),
                  count=report.get("count", 0), verified=bool((state.get("table") or {}).get("verified")), state=state)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return ident


def items():
    """기록 목록(최근 저장이 위). 상세 결과(state)는 빼고 한 줄 요약만."""
    out = []
    for p in history_dir().glob("*.json"):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
            out.append({k: r[k] for k in ("id", "saved_at", "hospital", "month", "manager", "total", "base_total", "base", "count", "verified")})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda r: (r["saved_at"], r["id"]), reverse=True)


def _path(ident):
    """id 의 기록 파일 위치. 폴더 밖을 가리킬 수 있는 id 면 None."""
    if not re.fullmatch(r"[^\\/:*?\"<>|]+", str(ident or "")):
        return None
    return history_dir() / f"{ident}.json"


def delete(ident):
    """기록 하나를 지운다. 지웠으면 True, 그런 기록이 없으면 False. 파일이 잠겨 있으면 OSError."""
    p = _path(ident)
    if p is None or not p.is_file():
        return False
    p.unlink()
    return True


def load(ident):
    """기록 하나의 결과(state) — 없거나 깨졌으면 None."""
    p = _path(ident)
    if p is None:
        return None
    try:
        r = json.loads(p.read_text(encoding="utf-8"))
        return dict(id=r["id"], saved_at=r["saved_at"], state=r["state"])
    except (OSError, ValueError, KeyError):
        return None
