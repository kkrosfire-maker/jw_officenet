"""SQLite 저장소. 환자 1명에 방문 기록 여러 건."""
import datetime as dt
import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
DATA_DIR = Path(os.environ.get("BONGSA_DATA") or APP_DIR / "data")
DB_PATH = DATA_DIR / "records.db"

PATIENT_FIELDS = [
    "chart_no", "name", "nationality", "sex", "birth", "age", "job", "address", "phone",
    "dm", "htn", "ca_hx", "al_atopy", "al_asthma", "al_rhinitis", "al_drug", "al_food", "al_others",
    "smoking", "smoking_amt", "alcohol", "alcohol_freq", "alcohol_amt", "history",
]
VISIT_FIELDS = [
    "visit_date", "place", "bp", "pulse", "temp", "weight", "glucose",
    "cc", "pi", "imp", "treatment", "rx", "writer",
]
FLAGS = {"dm", "htn", "al_atopy", "al_asthma", "al_rhinitis"}
NA_FIELDS = ("ca_hx", "al_drug", "al_food", "al_others")  # 비우면 N/A


class Conflict(Exception):
    pass


class Invalid(Exception):
    pass


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    pcols = ",".join(f"{f} TEXT NOT NULL DEFAULT ''" for f in PATIENT_FIELDS)
    vcols = ",".join(f"{f} TEXT NOT NULL DEFAULT ''" for f in VISIT_FIELDS)
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(f"CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY, {pcols},"
                    " version INTEGER NOT NULL DEFAULT 1, updated_at TEXT)")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_chart ON patients(chart_no)")
        con.execute("CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY,"
                    f" patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE, {vcols},"
                    " version INTEGER NOT NULL DEFAULT 1, updated_at TEXT)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_visit ON visits(patient_id, visit_date)")
        con.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")


def backup():
    """하루 한 번 data/backup 에 복사본. 최근 60개만 보관."""
    folder = DATA_DIR / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"records_{dt.date.today():%y%m%d}.db"
    if target.exists():
        return
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    for old in sorted(folder.glob("records_*.db"))[:-60]:
        old.unlink()


def get_setting(key, default=None):
    with connect() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with connect() as con:
        con.execute("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value))


def norm_date(value, label="날짜"):
    """'2026-3-5', '2026.03.05', '20260305', datetime → '2026-03-05'. 빈 값은 ''."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value or "").strip()
    if not text:
        return ""
    digits = text.replace(".", "-").replace("/", "-").strip("-")
    try:
        if digits.isdigit() and len(digits) == 8:
            return dt.datetime.strptime(digits, "%Y%m%d").strftime("%Y-%m-%d")
        return dt.datetime.strptime(digits.replace(" ", ""), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise Invalid(f"{label} 형식이 잘못되었습니다: {text} (예: 2026-03-05)")


def clean_rx(value):
    rows = json.loads(value) if isinstance(value, str) and value else value or []
    out = []
    for r in rows:
        item = {k: str(r.get(k) or "").strip() for k in ("drug", "dose", "freq", "days")}
        if item["drug"]:
            out.append(item)
    return json.dumps(out, ensure_ascii=False) if out else ""


def _clean(data, fields):
    row = {}
    for f in fields:
        v = data.get(f)
        if f == "rx":
            row[f] = clean_rx(v)
        elif f in FLAGS:
            row[f] = "1" if str(v or "").strip() not in ("", "0", "False", "N", "n") else ""
        else:
            row[f] = str(v if v is not None else "").strip()
    return row


def _write(con, table, row, row_id=None, version=None):
    row["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    cols = list(row)
    if row_id is None:
        cur = con.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                          [row[c] for c in cols])
        return cur.lastrowid
    cur = con.execute(
        f"UPDATE {table} SET {','.join(c + '=?' for c in cols)}, version=version+1 WHERE id=? AND version=?",
        [row[c] for c in cols] + [row_id, version])
    if cur.rowcount != 1:
        raise Conflict("다른 기기에서 먼저 수정했습니다. 화면을 새로 연 뒤 다시 입력해 주세요.")
    return row_id


def next_chart_no(con):
    row = con.execute("SELECT MAX(CAST(chart_no AS INTEGER)) n FROM patients").fetchone()
    return str((row["n"] or 0) + 1)


def save_patient(data, pid=None, con=None):
    if con is None:
        with connect() as own:
            own.execute("BEGIN IMMEDIATE")  # 번호 자동부여가 겹치지 않게
            return save_patient(data, pid, own)
    row = _clean(data, PATIENT_FIELDS)
    if not row["name"]:
        raise Invalid("성명을 입력해 주세요.")
    for f in NA_FIELDS:
        row[f] = row[f] or "N/A"
    row["birth"] = norm_date(row["birth"], "생년월일")
    if not row["chart_no"]:
        row["chart_no"] = next_chart_no(con)
    try:
        return _write(con, "patients", row, pid, data.get("version"))
    except sqlite3.IntegrityError:
        raise Invalid(f"No. {row['chart_no']} 은(는) 이미 사용 중입니다.")


def save_visit(data, patient_id, vid=None, con=None):
    if con is None:
        with connect() as own:
            return save_visit(data, patient_id, vid, own)
    row = _clean(data, VISIT_FIELDS)
    row["visit_date"] = norm_date(row["visit_date"], "진료일") or dt.date.today().isoformat()
    row["patient_id"] = patient_id
    return _write(con, "visits", row, vid, data.get("version"))


def visit_dict(row):
    d = dict(row)
    d["rx"] = json.loads(d["rx"]) if d.get("rx") else []
    return d


def get_patient(pid):
    with connect() as con:
        p = con.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if not p:
            return None
        visits = con.execute("SELECT * FROM visits WHERE patient_id=? ORDER BY visit_date, id", (pid,)).fetchall()
    return {**dict(p), "visits": [visit_dict(v) for v in visits]}


def search(q="", limit=100):
    like = f"%{q.strip()}%"
    with connect() as con:
        rows = con.execute(
            "SELECT p.id, p.chart_no, p.name, p.sex, p.birth, p.age, p.nationality, p.phone,"
            " MAX(v.visit_date) last_visit, COUNT(v.id) visit_count"
            " FROM patients p LEFT JOIN visits v ON v.patient_id=p.id"
            " WHERE p.name LIKE ? OR p.chart_no=? OR p.phone LIKE ? OR p.birth LIKE ?"
            " GROUP BY p.id ORDER BY COALESCE(MAX(v.updated_at), p.updated_at) DESC LIMIT ?",
            (like, q.strip(), like, like, limit)).fetchall()
    return [dict(r) for r in rows]


def all_records():
    with connect() as con:
        patients = [dict(r) for r in con.execute("SELECT * FROM patients ORDER BY CAST(chart_no AS INTEGER), chart_no")]
        visits = [visit_dict(r) for r in con.execute("SELECT * FROM visits ORDER BY visit_date, id")]
    return patients, visits


def suggestions():
    """이전에 입력한 값 자동완성용."""
    patients, visits = all_records()
    def uniq(values):
        count = {}
        for v in values:
            if v:
                count[v] = count.get(v, 0) + 1
        return sorted(count, key=lambda k: -count[k])[:200]
    return {
        "place": uniq(v["place"] for v in visits),
        "writer": uniq(v["writer"] for v in visits),
        "imp": uniq(v["imp"] for v in visits),
        "drug": uniq(r["drug"] for v in visits for r in v["rx"]),
        "nationality": uniq(p["nationality"] for p in patients),
    }
