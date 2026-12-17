"""SQLite 저장소. 환자 1명에 방문 기록 여러 건.

봉사 목록(outings) = 날짜 + 지역 (예: 2026.01.10 장봉도). 환자는 지역에 속하고 No. 는 지역별로 매긴다.
진료는 '진료일 + 환자의 지역' 목록에 자동으로 들어간다(attend 에 환자 등록)."""
import datetime as dt
import json
import os
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).parent
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
DATA_DIR = Path(os.environ.get("BONGSA_DATA") or APP_DIR / "data")
DB_PATH = DATA_DIR / "records.db"
EXAM_DIR = DATA_DIR / "exams"  # 검사 사진·PDF 원본. DB 에는 파일 이름만 둔다

PATIENT_FIELDS = [
    "region", "chart_no", "name", "nationality", "sex", "birth", "age", "job", "address", "phone",
    "dm", "htn", "ca_hx", "al_atopy", "al_asthma", "al_rhinitis", "al_drug", "al_food", "al_others",
    "smoking", "smoking_amt", "alcohol", "alcohol_freq", "alcohol_amt", "history",
]
VISIT_FIELDS = [
    "visit_date", "place", "bp", "pulse", "temp", "weight", "glucose",
    "cc", "pi", "imp", "treatment", "rx", "dept", "writer",
]
FLAGS = {"dm", "htn", "al_atopy", "al_asthma", "al_rhinitis"}
DEPTS = ["내과", "가정의학과", "정형외과", "신경외과", "외과", "피부과", "안과", "이비인후과", "비뇨의학과", "산부인과",
         "재활의학과", "치과", "한의과"]  # 진료과 칸의 기본 후보
EXAM_KINDS = ["X-ray", "초음파", "혈액검사", "기타"]
EXAM_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
              ".webp": "image/webp", ".bmp": "image/bmp", ".pdf": "application/pdf"}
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
    _backup_before_region()
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(f"CREATE TABLE IF NOT EXISTS patients(id INTEGER PRIMARY KEY, {pcols},"
                    " version INTEGER NOT NULL DEFAULT 1, updated_at TEXT)")
        if "region" not in _columns(con, "patients"):  # v1.2 이하 자료
            con.execute("ALTER TABLE patients ADD COLUMN region TEXT NOT NULL DEFAULT ''")
        con.execute("DROP INDEX IF EXISTS ux_chart")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_region_chart ON patients(region, chart_no)")
        monthly = _take_monthly_lists(con)
        con.execute("CREATE TABLE IF NOT EXISTS outings(id INTEGER PRIMARY KEY, date TEXT NOT NULL,"
                    " region TEXT NOT NULL, UNIQUE(date, region))")
        con.execute("CREATE TABLE IF NOT EXISTS attend("
                    "outing_id INTEGER NOT NULL REFERENCES outings(id) ON DELETE CASCADE,"
                    " patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,"
                    " PRIMARY KEY(outing_id, patient_id))")
        con.execute("CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY,"
                    f" patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE, {vcols},"
                    " version INTEGER NOT NULL DEFAULT 1, updated_at TEXT)")
        if "dept" not in _columns(con, "visits"):  # 진료과가 없던 자료
            con.execute("ALTER TABLE visits ADD COLUMN dept TEXT NOT NULL DEFAULT ''")
        con.execute("CREATE INDEX IF NOT EXISTS ix_visit ON visits(patient_id, visit_date)")
        _split_by_date(con, monthly)
        con.execute("CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY,"
                    " patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,"
                    " exam_date TEXT NOT NULL, kind TEXT NOT NULL, memo TEXT NOT NULL DEFAULT '', created_at TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS exam_files(id INTEGER PRIMARY KEY,"
                    " exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,"
                    " name TEXT NOT NULL, stored TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)")


def _columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]


def _copy_db(target):
    src, dst = sqlite3.connect(DB_PATH), sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def _take_monthly_lists(con):
    """연월 단위였던 봉사 목록(v1.3)을 꺼내고 옛 표를 지운다."""
    if "ym" not in _columns(con, "outings"):
        return []
    rows = [(o["ym"], o["region"], [a[0] for a in con.execute(
        "SELECT patient_id FROM attend WHERE outing_id=?", (o["id"],))]) for o in con.execute("SELECT * FROM outings").fetchall()]
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")  # 중간에 멈추면 옛 표가 그대로 남도록
    con.execute("DROP TABLE attend")
    con.execute("DROP TABLE outings")
    return rows


def _split_by_date(con, monthly):
    """진료가 있으면 진료일 목록으로, 진료 없이 올라 있던 환자는 그 달 마지막 봉사일(없으면 1일) 목록으로."""
    for ym, region, people in monthly:
        seen = con.execute("SELECT v.patient_id, v.visit_date FROM visits v JOIN patients p ON p.id=v.patient_id"
                           " WHERE p.region=? AND substr(v.visit_date,1,7)=?", (region, ym)).fetchall()
        for r in seen:
            _attend(con, ensure_outing(con, r["visit_date"], region), r["patient_id"])
        waiting = set(people) - {r["patient_id"] for r in seen}
        if waiting or not seen:
            last = ensure_outing(con, max((r["visit_date"] for r in seen), default=ym + "-01"), region)
            for pid in waiting:
                _attend(con, last, pid)


def _backup_before_region():
    """목록 구조가 다른 예전 자료(지역 없음, 연월 단위)를 바꾸기 전에 한 번 복사해 둔다."""
    if not DB_PATH.exists():
        return
    with connect() as con:
        cols, lists_ = _columns(con, "patients"), _columns(con, "outings")
    if (cols and "region" not in cols) or "ym" in lists_:
        folder = DATA_DIR / "backup"
        folder.mkdir(parents=True, exist_ok=True)
        _copy_db(folder / f"before_convert_{dt.datetime.now():%y%m%d_%H%M%S}.db")


def backup():
    """하루 한 번 data/backup 에 복사본. 최근 60개만 보관."""
    folder = DATA_DIR / "backup"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"records_{dt.date.today():%y%m%d}.db"
    if target.exists():
        return
    _copy_db(target)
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


def norm_region(value):
    return " ".join(str(value or "").split())


def ensure_outing(con, date, region):
    con.execute("INSERT OR IGNORE INTO outings(date, region) VALUES(?,?)", (date, region))
    return con.execute("SELECT id FROM outings WHERE date=? AND region=?", (date, region)).fetchone()["id"]


def add_outing(date, region):
    region = norm_region(region)
    date = norm_date(date, "방문 날짜")
    if not date:
        raise Invalid("방문 날짜를 입력해 주세요.")
    if not region:
        raise Invalid("지역명을 입력해 주세요.")
    with connect() as con:
        return ensure_outing(con, date, region)


def get_outing(con, oid):
    row = con.execute("SELECT * FROM outings WHERE id=?", (oid,)).fetchone()
    if not row:
        raise Invalid("봉사 목록을 찾을 수 없습니다. 화면을 새로 열어 주세요.")
    return row


def delete_outing(oid):
    with connect() as con:
        if con.execute("SELECT 1 FROM attend WHERE outing_id=?", (oid,)).fetchone():
            raise Invalid("환자가 있는 목록은 삭제할 수 없습니다.")
        con.execute("DELETE FROM outings WHERE id=?", (oid,))


def _attend(con, oid, pid):
    con.execute("INSERT OR IGNORE INTO attend VALUES(?,?)", (oid, pid))


def attend(oid, pid):
    """같은 지역의 기존 주민을 이번 목록에 올린다."""
    with connect() as con:
        outing = get_outing(con, oid)
        p = con.execute("SELECT region FROM patients WHERE id=?", (pid,)).fetchone()
        if not p or p["region"] != outing["region"]:
            raise Invalid(f"{outing['region']} 주민이 아닙니다.")
        _attend(con, oid, pid)


def _visits_on(con, pid, date):
    return con.execute("SELECT COUNT(*) FROM visits WHERE patient_id=? AND visit_date=?",
                       (pid, date)).fetchone()[0]


def unattend(oid, pid):
    with connect() as con:
        if _visits_on(con, pid, get_outing(con, oid)["date"]):
            raise Invalid("이 목록에 진료 기록이 있어 뺄 수 없습니다.")
        con.execute("DELETE FROM attend WHERE outing_id=? AND patient_id=?", (oid, pid))


def _move_region(con, pid, region):
    """환자의 지역이 바뀌면 참여했던 날을 새 지역 목록으로 옮긴다."""
    dates = {r[0] for r in con.execute(
        "SELECT o.date FROM attend a JOIN outings o ON o.id=a.outing_id WHERE a.patient_id=?"
        " UNION SELECT visit_date FROM visits WHERE patient_id=?", (pid, pid))}
    con.execute("DELETE FROM attend WHERE patient_id=?", (pid,))
    if region:
        for date in dates:
            _attend(con, ensure_outing(con, date, region), pid)


def next_chart_no(con, region):
    """지역마다 1번부터."""
    row = con.execute("SELECT MAX(CAST(chart_no AS INTEGER)) n FROM patients WHERE region=?", (region,)).fetchone()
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
    outing = get_outing(con, data["outing_id"]) if data.get("outing_id") else None
    row["region"] = outing["region"] if outing else norm_region(row["region"])
    old = con.execute("SELECT region, chart_no FROM patients WHERE id=?", (pid,)).fetchone() if pid else None
    moved = old and old["region"] != row["region"]
    if moved and row["chart_no"] == old["chart_no"]:
        row["chart_no"] = ""  # 지역이 바뀌면 그 지역 번호를 새로 받는다
    if not row["chart_no"]:
        row["chart_no"] = next_chart_no(con, row["region"])
    try:
        saved = _write(con, "patients", row, pid, data.get("version"))
    except sqlite3.IntegrityError:
        raise Invalid(f"{row['region']} No. {row['chart_no']} 은(는) 이미 사용 중입니다.".strip())
    if moved:
        _move_region(con, saved, row["region"])
    if outing:
        _attend(con, outing["id"], saved)
    return saved


def save_visit(data, patient_id, vid=None, con=None):
    if con is None:
        with connect() as own:
            return save_visit(data, patient_id, vid, own)
    row = _clean(data, VISIT_FIELDS)
    row["visit_date"] = norm_date(row["visit_date"], "진료일") or dt.date.today().isoformat()
    row["patient_id"] = patient_id
    old = con.execute("SELECT visit_date FROM visits WHERE id=?", (vid,)).fetchone() if vid else None
    saved = _write(con, "visits", row, vid, data.get("version"))
    region = con.execute("SELECT region FROM patients WHERE id=?", (patient_id,)).fetchone()["region"]
    if region:
        date = row["visit_date"]
        _attend(con, ensure_outing(con, date, region), patient_id)
        before = old["visit_date"] if old else date
        if before != date and not _visits_on(con, patient_id, before):  # 진료일을 고친 경우
            con.execute("DELETE FROM attend WHERE patient_id=? AND outing_id IN"
                        " (SELECT id FROM outings WHERE date=? AND region=?)", (patient_id, before, region))
    return saved


def add_exam(pid, data, files):
    """검사결과 1건. files 는 업로드 파일들(FileStorage)."""
    date = norm_date(data.get("exam_date"), "검사일")
    kind, memo = str(data.get("kind") or ""), str(data.get("memo") or "").strip()
    files = [f for f in files if f.filename]
    if not date:
        raise Invalid("검사일을 입력해 주세요.")
    if kind not in EXAM_KINDS:
        raise Invalid("검사 종류를 골라 주세요.")
    if not files and not memo:
        raise Invalid("파일을 고르거나 결과 내용을 입력해 주세요.")
    for f in files:
        if Path(f.filename).suffix.lower() not in EXAM_TYPES:
            raise Invalid(f"사진(jpg, png 등)이나 PDF 만 올릴 수 있습니다: {f.filename}")
    EXAM_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    try:
        for f in files:
            stored = uuid.uuid4().hex + Path(f.filename).suffix.lower()
            saved.append((f.filename, stored))
            f.save(EXAM_DIR / stored)
        with connect() as con:
            if not con.execute("SELECT 1 FROM patients WHERE id=?", (pid,)).fetchone():
                raise Invalid("환자를 찾을 수 없습니다.")
            eid = con.execute("INSERT INTO exams(patient_id, exam_date, kind, memo, created_at) VALUES(?,?,?,?,?)",
                              (pid, date, kind, memo, dt.datetime.now().isoformat(timespec="seconds"))).lastrowid
            con.executemany("INSERT INTO exam_files(exam_id, name, stored) VALUES(?,?,?)",
                            [(eid, name, stored) for name, stored in saved])
    except BaseException:
        _remove_files(stored for _, stored in saved)
        raise
    return eid


def _remove_files(names):
    for name in names:
        (EXAM_DIR / name).unlink(missing_ok=True)


def exams(pid=None):
    """검사결과. 최근 검사일부터. pid 가 없으면 전체."""
    with connect() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT e.*, p.region, p.chart_no, p.name FROM exams e JOIN patients p ON p.id=e.patient_id"
            + (" WHERE e.patient_id=?" if pid else "") + " ORDER BY e.exam_date DESC, e.id", (pid,) if pid else ())]
        files = {}
        for f in con.execute("SELECT id, exam_id, name FROM exam_files ORDER BY id"):
            files.setdefault(f["exam_id"], []).append({"id": f["id"], "name": f["name"]})
    for r in rows:
        r["files"] = files.get(r["id"], [])
    return rows


def exam_file(fid):
    with connect() as con:
        row = con.execute("SELECT name, stored FROM exam_files WHERE id=?", (fid,)).fetchone()
    if not row or not (EXAM_DIR / row["stored"]).exists():
        raise Invalid("검사 파일을 찾을 수 없습니다.")
    return EXAM_DIR / row["stored"], row["name"], EXAM_TYPES[Path(row["stored"]).suffix]


def _delete_with_files(where, sql, row_id):
    with connect() as con:
        names = [r[0] for r in con.execute(
            f"SELECT f.stored FROM exam_files f JOIN exams e ON e.id=f.exam_id WHERE {where}=?", (row_id,))]
        con.execute(sql, (row_id,))
    _remove_files(names)


def delete_exam(eid):
    _delete_with_files("e.id", "DELETE FROM exams WHERE id=?", eid)


def delete_patient(pid):
    _delete_with_files("e.patient_id", "DELETE FROM patients WHERE id=?", pid)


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
        outings = con.execute("SELECT o.* FROM outings o JOIN attend a ON a.outing_id=o.id WHERE a.patient_id=?"
                              " ORDER BY o.date DESC", (pid,)).fetchall()
    return {**dict(p), "visits": [visit_dict(v) for v in visits], "outings": [dict(o) for o in outings],
            "exams": exams(pid)}


def lists():
    """환자목록·진료목록 화면용. 봉사 목록은 최근 날짜부터, 진료는 최근 진료일부터."""
    with connect() as con:
        outings = [dict(r) for r in con.execute("SELECT * FROM outings ORDER BY date DESC, region")]
        patients = [dict(r) for r in con.execute(
            "SELECT id, region, chart_no, name, sex, birth, age, nationality, phone FROM patients"
            " ORDER BY region, CAST(chart_no AS INTEGER), chart_no")]
        joined = con.execute("SELECT outing_id, patient_id FROM attend").fetchall()
        visits = [visit_dict(r) for r in con.execute(
            "SELECT id, patient_id, visit_date, place, cc, imp, treatment, rx, dept FROM visits"
            " ORDER BY visit_date DESC, id DESC")]
    byid = {p["id"]: p for p in patients}
    for p in patients:
        p["outings"] = []
    for a in joined:
        byid[a["patient_id"]]["outings"].append(a["outing_id"])
    ids = {(o["date"], o["region"]): o["id"] for o in outings}
    for v in visits:
        v["outing_id"] = ids.get((v["visit_date"], byid[v["patient_id"]]["region"]))
    return {"outings": outings, "patients": patients, "visits": visits}


def search(q="", limit=100):
    like = f"%{q.strip()}%"
    with connect() as con:
        rows = con.execute(
            "SELECT p.id, p.region, p.chart_no, p.name, p.sex, p.birth, p.age, p.nationality, p.phone,"
            " MAX(v.visit_date) last_visit, COUNT(v.id) visit_count"
            " FROM patients p LEFT JOIN visits v ON v.patient_id=p.id"
            " WHERE p.name LIKE ? OR p.chart_no=? OR p.phone LIKE ? OR p.birth LIKE ?"
            " GROUP BY p.id ORDER BY COALESCE(MAX(v.updated_at), p.updated_at) DESC LIMIT ?",
            (like, q.strip(), like, like, limit)).fetchall()
    return [dict(r) for r in rows]


def all_records():
    with connect() as con:
        patients = [dict(r) for r in con.execute("SELECT * FROM patients ORDER BY region, CAST(chart_no AS INTEGER), chart_no")]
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
        "dept": uniq([v["dept"] for v in visits] + DEPTS),
        "writer": uniq(v["writer"] for v in visits),
        "imp": uniq(v["imp"] for v in visits),
        "drug": uniq(r["drug"] for v in visits for r in v["rx"]),
        "nationality": uniq(p["nationality"] for p in patients),
        "region": uniq(p["region"] for p in patients),
    }
