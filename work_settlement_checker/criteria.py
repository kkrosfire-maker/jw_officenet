"""'정산불가 기준' 탭 — 정산 대시보드(work_settlement_dashboard)가 저장한 기준표를 읽기만 한다. 수정은 그쪽에서 한다.

기준표를 어디서 읽는지는 이 모듈만 안다(나중에 공통 기준 파일로 옮기면 여기만 바꾼다).
"""
import json
import os
from pathlib import Path


def source_path():
    """대시보드의 데이터 파일. SETTLEMENT_CHECKER_CRITERIA 로 바꿀 수 있다(시험용)."""
    override = os.environ.get("SETTLEMENT_CHECKER_CRITERIA")
    if override:
        return Path(override)
    return Path(os.environ.get("APPDATA") or Path.home()) / "정원유니어스정산대시보드" / "dashboard.json"


def load():
    """dict(ok, rows, history, saved_at, path) — 실패하면 ok=False 와 error."""
    path = source_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = [_row(c) for c in data["criteria"]]
        history = [dict(n=h["n"], d=h.get("d") or "", x=h.get("x") or "") for h in data.get("history") or []]
    except FileNotFoundError:
        return dict(ok=False, path=str(path), error="정산 대시보드의 데이터 파일이 없습니다. 정산 대시보드를 한 번 실행해 주세요.")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return dict(ok=False, path=str(path), error=f"기준표를 읽지 못했습니다: {e}")
    rows.sort(key=lambda r: r["name"])
    return dict(ok=True, path=str(path), rows=rows, history=history, saved_at=data.get("saved_at") or "")


def _row(c):
    """ua·ub·uc = 표의 값, a·b·c = 대화에서 확인된 최신값. 표를 아직 안 고친 줄(변경·신규)만 최신값을 따로 보여준다."""
    flag = c.get("flag") or ""
    pending = flag in ("변경", "신규")
    values = [c.get(k) or "" for k in ("ua", "ub", "uc")]
    latest = [c.get(k) or "" for k in ("a", "b", "c")]
    return dict(name=c["n"], values=values,
                latest=[new if pending and new != old else "" for old, new in zip(values, latest)],
                etc=c.get("etc") or "", updated=c.get("upd") or c.get("dt") or "", flag=flag,
                source=(c.get("src") or "") if pending else "")
