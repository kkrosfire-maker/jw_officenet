"""마감폴더 — "이 달 작업 엑셀과 통계 사진은 어디인가"를 한곳에서 답한다 (사진 프로그램·정산 알림 공통).

  마감 위치(바탕화면\\정원유니어스\\02.마감)\\{처방월:02d}월 마감\\ 01.원본 · 02.입력대기 · 03.입력완료
  처방월 = 입력월의 전달. 작업 엑셀 1.통계입력_yymm.xlsx(yymm = 입력 연월)과 저장한 통계 사진은 02.입력대기.

작업 엑셀: 정산 알림에서 등록한 파일 > 마감폴더의 파일. 마감 위치가 없는 PC에서는 사진 프로그램의 저장 폴더.
"""
import datetime
import errno
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import ledger

SUBFOLDERS = ("01.원본", "02.입력대기", "03.입력완료")
WAITING = SUBFOLDERS[1]
STALE_DAYS = 180          # 폴더 이름에 연도가 없어서, 이보다 오래 손대지 않은 같은 이름의 폴더는 지난해 것으로 본다


class StaleFolder(OSError):
    def __init__(self, folder):
        super().__init__(f"'{folder.name}' 폴더가 오래전 것(지난해 자료)으로 보여 쓰지 않았습니다. "
                         f"그 폴더 이름을 바꾸거나 옮긴 뒤 다시 해 주세요: {folder}")


# ── 위치 ────────────────────────────────────────────────────────────────

def root_dir():
    return Path(os.environ.get("JW_CLOSE_ROOT") or Path.home() / "Desktop" / "정원유니어스" / "02.마감")


def available():
    """마감 위치가 있는 PC인가."""
    return root_dir().is_dir()


def close_month(month):
    """입력월 → 마감폴더의 달(전달). 1월 → 12월."""
    return (month - 2) % 12 + 1


def previous_month(year, month):
    return (year, month - 1) if month > 1 else (year - 1, 12)


def work_name(year, month):
    return f"1.통계입력_{year % 100:02d}{month:02d}.xlsx"


def folder(month):
    return root_dir() / f"{close_month(month):02d}월 마감"


def default_work_file(year, month):
    return folder(month) / WAITING / work_name(year, month)


# ── 등록한 작업 엑셀 (정산 알림의 '작업 엑셀'·끌어다 놓기·마감폴더 만들기가 적는다) ─────

def registry_dir():
    return Path(os.environ.get("SETTLEMENT_CHECKER_DIR")
                or Path(os.environ.get("APPDATA", ".")) / "settlement_checker")


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def _key(year, month):
    return f"work_{year % 100:02d}{month:02d}"


def registered(year, month):
    """등록해 둔 그 달 작업 엑셀. 없거나 파일이 사라졌으면 None."""
    p = _read_json(registry_dir() / "config.json").get(_key(year, month))
    return Path(p) if p and Path(p).exists() else None


def register(year, month, path):
    f = registry_dir() / "config.json"
    cfg = _read_json(f)
    cfg[_key(year, month)] = str(path)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


# ── 그 달의 작업 엑셀 ────────────────────────────────────────────────────

def work_file(year, month):
    """그 달 작업 엑셀(있는 파일). 없으면 None."""
    p = registered(year, month)
    if p:
        return p
    if available():
        p = default_work_file(year, month)
    else:
        out = _read_json(Path(os.environ.get("APPDATA", "")) / "photo_rename" / "config.json").get("out_dir")
        p = Path(out) / work_name(year, month) if out else None
    return p if p and p.exists() else None


@dataclass
class Place:
    """사진을 저장할 때 쓰는 위치."""
    jpg_dir: Path
    work: Path                      # 이번 달 작업 엑셀 (아직 없을 수 있음)
    previous: "Path | None"         # 새로 만들 때 이어 올 지난달 작업 엑셀
    auto: bool                      # 마감폴더를 자동으로 쓰는가


def place(today=None, manual_dir=None, override=None):
    """입력월 = 오늘의 달. 마감 위치가 있으면 그 달 마감폴더(override = 이번 달만 직접 고른 JPG 폴더),
    없으면 직접 고른 폴더(manual_dir). 정할 수 없으면 None."""
    t = today or datetime.date.today()
    if not available():
        if not manual_dir:
            return None
        return Place(Path(manual_dir), ledger.work_excel_path(manual_dir, t), None, False)
    jpg = Path(override) if override else folder(t.month) / WAITING
    return Place(jpg, work_file(t.year, t.month) or default_work_file(t.year, t.month),
                 work_file(*previous_month(t.year, t.month)), True)


def _newest(path):
    newest = path.stat().st_mtime
    for base, dirs, files in os.walk(path):
        for n in dirs + files:
            try:
                newest = max(newest, os.stat(os.path.join(base, n)).st_mtime)
            except OSError:
                pass
    return newest


def check_current(path, today=None):
    """같은 이름의 지난해 폴더에 새 자료가 섞이지 않게, 오래된 폴더면 StaleFolder."""
    t = today or datetime.date.today()
    age = datetime.datetime.combine(t, datetime.time()) - datetime.datetime.fromtimestamp(_newest(path))
    if age.days > STALE_DAYS:
        raise StaleFolder(path)


def prepare(year, month, today=None):
    """저장 전에 그 달 마감폴더를 갖춘다(없으면 하위 폴더까지 만들고, 있으면 02.입력대기만 확인). 02.입력대기 경로."""
    f = folder(month)
    if not f.is_dir():
        for s in SUBFOLDERS:
            (f / s).mkdir(parents=True, exist_ok=True)
    elif not (f / WAITING / work_name(year, month)).exists():
        check_current(f, today)
    (f / WAITING).mkdir(exist_ok=True)
    return f / WAITING


# ── 마감폴더 만들기 (정산 알림의 버튼) ───────────────────────────────────

@dataclass
class Plan:
    month: int                      # 입력월(작업 엑셀의 달)
    folder: Path                    # 처방월 이름의 마감폴더
    exists: bool                    # 'mm월 마감' 폴더가 이미 있는가
    missing: list                   # 새로 만들 하위 폴더
    excel: str                      # keep: 02.입력대기에 이미 있음 / move: 옮김 / create: 지난달 것으로 새로 만듦
    source: "Path | None"           # elsewhere: 다른 곳 파일을 그대로 둠 / none: 엑셀이 없음
    target: Path                    # 02.입력대기의 작업 엑셀 자리
    current: "Path | None" = None   # 지금 프로그램이 읽고 있는 그 달 작업 엑셀


def plan(year, month, current=None, previous=None, today=None):
    """current/previous = 이번 달·지난달 작업 엑셀 경로(없으면 None). 파일은 건드리지 않는다."""
    root = root_dir()
    if not root.is_dir():
        raise FileNotFoundError(f"마감 폴더 위치를 찾지 못했습니다: {root}")
    home = folder(month)
    target = default_work_file(year, month)
    current = Path(current) if current else None
    if home.is_dir() and not target.exists():
        check_current(home, today)
    if target.exists():
        excel, source = "keep", target
    elif current:
        source = current
        # 이미 어느 마감폴더 안에 정리돼 있거나 이름이 다른 파일은 옮기지 않는다
        filed = root.resolve() in current.resolve().parents
        excel = "elsewhere" if filed or current.name != target.name else "move"
    elif previous:
        excel, source = "create", Path(previous)
    else:
        excel, source = "none", None
    return Plan(month, home, home.is_dir(), [s for s in SUBFOLDERS if not (home / s).is_dir()],
                excel, source, target, current)


def apply(p):
    """계획대로 폴더를 만들고 엑셀을 둔다. 02.입력대기에 그 달 엑셀이 있게 되면 그 경로, 아니면 None.
    엑셀이 열려 있어 옮기지 못하면 PermissionError (폴더는 만들어진 상태로 남고, 다시 누르면 이어서 한다)."""
    for s in SUBFOLDERS:
        (p.folder / s).mkdir(parents=True, exist_ok=True)
    if p.excel == "keep":
        return p.target
    if p.target.exists():
        raise FileExistsError(f"같은 이름의 파일이 이미 있습니다: {p.target}")
    if p.excel == "move":
        _move(p.source, p.target)
        return p.target
    if p.excel == "create":
        if ledger.create_work_file(p.source, p.target, f"{p.month}월"):
            return p.target
        p.target.unlink(missing_ok=True)            # 이어올 줄이 없으면 빈 파일을 남기지 않는다
    return None


def _move(source, target):
    try:
        os.rename(source, target)                   # shutil.move 는 열린 파일을 복사해 두 벌을 만들 수 있어 쓰지 않는다
    except OSError as e:
        if getattr(e, "winerror", None) != 17 and e.errno != errno.EXDEV:      # 다른 드라이브일 때만 복사 후 삭제
            raise
        shutil.copy2(source, target)
        try:
            os.remove(source)
        except OSError:
            os.remove(target)
            raise
