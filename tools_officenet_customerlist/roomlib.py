# 호실 자동 배정 + 고객list(엑셀) 읽기/쓰기. 서버(server.py)에서 사용.
import os, re
from datetime import datetime

def real_desktop():
    """이 PC의 실제 바탕화면 경로 (OneDrive 로 옮겨진 PC 도 처리)"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and os.path.isdir(buf.value): return buf.value
    except Exception: pass
    d = os.path.join(os.environ.get("USERPROFILE", os.path.expanduser("~")), "Desktop")
    return d if os.path.isdir(d) else os.path.expanduser("~")
DESKTOP = real_desktop()
def _cfg_xlsx():      # 엑셀 위치는 app_config.json 의 "xlsx" 에서 바꿀 수 있음 (없으면 바탕화면)
    try:
        import json
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_config.json"), encoding="utf-8") as f: return json.load(f).get("xlsx")
    except (OSError, ValueError): return None
XLSX = os.environ.get("JW_XLSX") or _cfg_xlsx() or os.path.join(DESKTOP, "정원오피스넷_고객관리_통합본.xlsx")
SHEET = "고객마스터"
FIRST_ROW = 5
LETTERS = "DEFGH"          # 비상주 호실 문자 (A~C 는 상주)
# 이 파일의 열 문자(A~AB)는 '개인/법인' 열이 없는 옛 구성 기준. 새 구성(C열=개인/법인)이면 C 이후를 한 칸 밀어 씀.
CT_HEAD = "개인/법인"      # 열 키는 "CT"

def _col(col, has_ct):
    """옛 구성 열 문자 -> 실제 열 문자"""
    if col == "CT": return "C"
    if not has_ct: return col
    n = 0
    for ch in col: n = n * 26 + ord(ch) - 64
    if n >= 3: n += 1
    out = ""
    while n: n, m = divmod(n - 1, 26); out = chr(65 + m) + out
    return out

def _has_ct(ws):           # openpyxl 시트
    head = next(ws.iter_rows(min_row=FIRST_ROW - 1, max_row=FIRST_ROW - 1, max_col=3, values_only=True))
    return head[2] == CT_HEAD

def _has_ct_com(ws): return ws.Range(f"C{FIRST_ROW - 1}").Value == CT_HEAD

def _seq():
    """D01~D10, E01~E10 … H01~H10, 다음 D11~D20 … 형태로 끝없이 생성"""
    b = 0
    while True:
        for L in LETTERS:
            for n in range(b*10+1, b*10+11):
                yield f"{L}{n:02d}"
        b += 1

def base(room):            # 'A18(2)' -> 'A18'
    return re.sub(r"\(\d+\)$", "", (room or "").strip())

def next_room(used):
    """개인·법인 공통. used(계약 중인 호실)를 건너뛰고 앞에서부터 빈 번호를 채움."""
    bases = {base(r) for r in used}
    for r in _seq():
        if r not in bases: return r

def resolve_room(room, used):
    """직접 입력한 호실이 이미 있으면 (2), (3)… 을 붙임"""
    room = (room or "").strip()
    if not room: return ""
    used = set(used)
    if room not in used: return room
    b = base(room); n = 2
    while f"{b}({n})" in used: n += 1
    return f"{b}({n})"

def read_master():
    import openpyxl
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=False)
    ws = wb[SHEET]; rooms = []; active = []; nums = {"S": 0, "N": 0}; last = FIRST_ROW - 1
    ct = _has_ct(ws)
    for i, row in enumerate(ws.iter_rows(min_row=FIRST_ROW, max_col=13 if ct else 12, values_only=True), start=FIRST_ROW):
        if ct: row = row[:2] + row[3:]
        a, b, c = row[0], row[1], row[2]; status = row[11]
        if a:
            last = i
            m = re.match(r"([SN])(\d+)$", str(a))
            if m: nums[m.group(1)] = max(nums[m.group(1)], int(m.group(2)))
        if c:
            rooms.append(str(c).strip())
            if status not in ("퇴실", "취소"): active.append(str(c).strip())   # 퇴실·취소 호실은 겹침 판정에서 제외
    wb.close()
    return {"rooms": rooms, "active": active, "nums": nums, "last": last}

def _excel_wb():
    import pythoncom, win32com.client
    pythoncom.CoInitialize()
    xl = win32com.client.Dispatch("Excel.Application")
    locked = "엑셀이 읽기 전용으로 열려 저장할 수 없어요. 다른 PC나 창에서 엑셀을 닫은 뒤 다시 시도해 주세요."
    for wb in xl.Workbooks:
        if os.path.normcase(wb.FullName) == os.path.normcase(XLSX):
            if wb.ReadOnly: raise RuntimeError(locked)
            return xl, wb, False
    alerts = xl.DisplayAlerts
    xl.DisplayAlerts = False      # '사용 중' 안내창에 멈추지 않고 읽기 전용으로 열리게 한 뒤 아래에서 확인
    try: wb = xl.Workbooks.Open(XLSX, Notify=False)
    finally: xl.DisplayAlerts = alerts
    if wb.ReadOnly:
        wb.Close(False)
        raise RuntimeError(locked)
    return xl, wb, True

def _pj(d):                # 날짜 문자열 -> 엑셀 날짜
    return (datetime.strptime(d, "%Y-%m-%d") - datetime(1899, 12, 30)).days if d else None   # 엑셀 날짜 일련번호(시간대 밀림 방지)

def _digits(x): return re.sub(r"\D", "", str(x or ""))

def read_rows():
    """고객마스터 전체 행을 {열문자: 값} 사전 목록으로 읽음"""
    import openpyxl
    from openpyxl.utils import get_column_letter as L
    wb = openpyxl.load_workbook(XLSX, read_only=True, data_only=False)
    ws = wb[SHEET]; out = []
    ct = _has_ct(ws)
    for i, row in enumerate(ws.iter_rows(min_row=FIRST_ROW, max_col=29 if ct else 28, values_only=True), start=FIRST_ROW):
        if not row[0]: continue
        kind2 = row[2] if ct else None
        if ct: row = row[:2] + row[3:]
        d = {L(k+1): v for k, v in enumerate(row)}; d["row"] = i
        if ct: d["CT"] = kind2
        out.append(d)
    wb.close()
    return out

def build_vals(c, kind, room):
    biz, jumin = "", ""
    bn = (c.get("bizNo") or "").strip()
    if re.fullmatch(r"\d{6}-\d{7}", bn): jumin = bn          # 주민번호 형태는 J열
    else: biz = bn
    if c.get("corp") and c.get("corpNo"): jumin = c["corpNo"]
    v = {"CT": "법인" if c.get("corp") else "개인", "C": room, "D": c.get("company") or c.get("rep") or "", "E": c.get("rep") or "", "F": c.get("rep") or "",
         "G": c.get("phone") or "", "H": c.get("email") or "", "I": biz, "J": jumin,
         "M": c.get("start") or "", "N": c.get("end") or ""}
    if kind == "비상주":
        if c.get("prepaid"): v.update({"P": "선납", "V": c.get("total") or ""})
    else:
        v.update({"P": "매월", "Q": c.get("deposit") or "", "S": c.get("disc") or ""})
    return v

LABEL = {"CT": CT_HEAD, "C": "호실", "D": "업체명", "E": "대표자", "G": "연락처", "H": "이메일", "I": "사업자번호", "J": "법인/주민번호",
         "M": "계약 시작일", "N": "계약 종료일", "P": "결제방식", "V": "선납 총액(VAT포함)", "Q": "보증금", "S": "월 이용료(공급가)"}

def _norm(col, v):
    if v in (None, ""): return ""
    if col in ("M", "N"): return v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else str(v)[:10]
    if col in ("V", "Q", "S"):
        try: return str(int(round(float(str(v).replace(",", "")))))
        except ValueError: return str(v)
    if col == "G": return _digits(v)
    if col in ("I", "J"): return _digits(v)
    return str(v).strip()

def _find(c, kind, rows, num_hint):
    """같은 고객의 기존 행 찾기: 이 화면에서 등록한 고객번호(연락처나 이름이 같을 때) → 계약중/예정인 같은 연락처
    → 연락처를 비워 둔 경우에는 계약중/예정인 같은 호실 + 같은 이름"""
    if num_hint:
        for r in rows:
            if r["A"] == num_hint and (_digits(r.get("G")) == _digits(c.get("phone")) or str(r.get("E") or "").strip() == (c.get("rep") or "").strip()):
                return r
    ph = _digits(c.get("phone"))
    if ph:
        for r in rows:
            if r.get("B") == kind and _digits(r.get("G")) == ph and r.get("L") in ("계약중", "예정", None): return r
        return None
    room = (c.get("room") or "").strip()
    rep, company = (c.get("rep") or "").strip(), (c.get("company") or "").strip()
    if room and (rep or company):
        for r in rows:
            if r.get("B") != kind or _digits(r.get("G")) or r.get("L") not in ("계약중", "예정", None): continue
            if str(r.get("C") or "").strip() != room: continue
            if rep and str(r.get("E") or "").strip() != rep: continue
            if company and str(r.get("D") or "").strip() != company: continue
            return r
    return None

def check(c):
    kind = "상주" if c["type"] == "resident" else "비상주"
    st = read_master(); rows = read_rows()
    ex = _find(c, kind, rows, c.get("num"))
    if not ex:
        return {"status": "new", "room": resolve_room(c.get("room", ""), st["active"])}
    new = build_vals(c, kind, c.get("room", ""))
    diffs = []
    for col, nv in new.items():
        if col == "F" or col not in LABEL: continue
        if nv in ("", None): continue                      # 화면에서 비워둔 값은 비교 안 함
        if col == "CT" and col not in ex: continue          # 옛 구성 엑셀에는 해당 열이 없음
        a, b = _norm(col, ex.get(col)), _norm(col, nv)
        if a != b: diffs.append({"col": col, "label": LABEL[col], "old": a or "(비어 있음)", "new": str(nv)})
    return {"status": "changed" if diffs else "dup", "num": ex["A"], "row": ex["row"], "room": ex.get("C"), "diffs": diffs, "name": ex.get("D") or ex.get("E") or ""}

def _write(ws, row, vals):
    ct = _has_ct_com(ws)
    for col, v in vals.items():
        if v in ("", None): continue
        if col == "CT" and not ct: continue
        cell = ws.Range(f"{_col(col, ct)}{row}")
        if col in ("M", "N"): cell.NumberFormat = "yyyy-mm-dd"; v = (datetime.strptime(v, "%Y-%m-%d") - datetime(1899, 12, 30)).days
        if col in ("G", "I", "J"): cell.NumberFormat = "@"
        cell.Value2 = v

def insert(c):
    st = read_master()
    kind = "상주" if c["type"] == "resident" else "비상주"
    prefix = "S" if kind == "상주" else "N"
    num = f"{prefix}{st['nums'][prefix]+1:03d}"
    room = resolve_room(c.get("room", ""), st["active"])
    row = st["last"] + 1
    vals = build_vals(c, kind, room)
    vals.update({"A": num, "B": kind, "L": "계약중", "T": "부과", "Y": "미발행", "AB": "고객정보 프로그램 " + datetime.now().strftime("%Y-%m-%d")})
    xl, wb, opened = _excel_wb()
    try:
        _write(wb.Worksheets(SHEET), row, vals); wb.Save()
    finally:
        if opened: wb.Close(False)
    return {"num": num, "room": room, "row": row}

def update(c):
    """같은 고객의 기존 행에서 달라진 칸만 고침"""
    r = check(c)
    if r["status"] != "changed": return r
    kind = "상주" if c["type"] == "resident" else "비상주"
    active = [x for x in read_master()["active"]]
    vals = {}
    for d in r["diffs"]:
        v = d["new"]
        if d["col"] == "C":
            others = list(active)
            if r["room"] in others: others.remove(r["room"])      # 자기 자신 호실은 제외하고 겹침 확인
            v = resolve_room(v, others)
        vals[d["col"]] = v
    if "E" in vals: vals["F"] = vals["E"]
    xl, wb, opened = _excel_wb()
    try:
        _write(wb.Worksheets(SHEET), r["row"], vals); wb.Save()
    finally:
        if opened: wb.Close(False)
    return {"num": r["num"], "row": r["row"], "room": vals.get("C", r["room"]), "changed": [d["label"] for d in r["diffs"]]}

def remove(c):
    """등록 취소: 같은 고객의 행에서 값만 지움(수식 칸은 그대로 둠)"""
    kind = "상주" if c["type"] == "resident" else "비상주"
    ex = _find(c, kind, read_rows(), c.get("num"))
    if not ex: return {"removed": False}
    xl, wb, opened = _excel_wb()
    try:
        ws = wb.Worksheets(SHEET); row = ex["row"]
        ct = _has_ct_com(ws)
        if str(ws.Range(f"A{row}").Value).strip() != str(ex["A"]).strip(): raise RuntimeError("엑셀이 바뀌어서 행을 다시 확인해야 해요. 다시 시도해 주세요.")
        for col in range(1, 30 if ct else 29):         # A~AB (새 구성은 A~AC)
            cell = ws.Cells(row, col)
            if not cell.HasFormula: cell.ClearContents()
        wb.Save()
    finally:
        if opened: wb.Close(False)
    return {"removed": True, "num": ex["A"], "row": row}

def fix_legacy_dupes():   # (퇴실·취소 행은 건너뜀)
    """엑셀에 이미 있는 같은 호실(A18 등)을 A18, A18(2), A18(3) 으로 정리 (1회성)"""
    xl, wb, opened = _excel_wb()
    out = []
    try:
        ws = wb.Worksheets(SHEET); seen = {}
        r = FIRST_ROW
        ct = _has_ct_com(ws); room_col, state_col = _col("C", ct), _col("L", ct)
        while ws.Range(f"A{r}").Value:
            v = ws.Range(f"{room_col}{r}").Value
            if v and ws.Range(f"{state_col}{r}").Value not in ("퇴실", "취소"):
                v = str(v).strip(); b = base(v); seen[b] = seen.get(b, 0) + 1
                want = b if seen[b] == 1 else f"{b}({seen[b]})"
                if v != want: ws.Range(f"{room_col}{r}").Value = want; out.append((r, v, want))
            r += 1
        wb.Save()
    finally:
        if opened: wb.Close(False)
    return out
