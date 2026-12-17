"""통계, 엑셀 내보내기/가져오기, 진료기록부(원본 워드 양식) 출력."""
import copy
import datetime as dt
import io
import re
import tempfile
import threading
from collections import Counter
from pathlib import Path

import docx
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

import db

TEMPLATE = db.RES_DIR / "인천의료사회봉사회 진료기록부.docx"

PATIENT_COLS = [
    ("지역", "region"), ("No", "chart_no"), ("성명", "name"), ("국적", "nationality"), ("성별(M/F)", "sex"),
    ("생년월일", "birth"), ("나이", "age"), ("직업", "job"), ("주소", "address"), ("연락처", "phone"),
    ("당뇨", "dm"), ("고혈압", "htn"), ("암병력", "ca_hx"), ("아토피", "al_atopy"), ("천식", "al_asthma"),
    ("비염", "al_rhinitis"), ("약알레르기", "al_drug"), ("음식알레르기", "al_food"), ("기타알레르기", "al_others"),
    ("흡연(Yes/No)", "smoking"), ("흡연량(개비/일)", "smoking_amt"), ("음주(Yes/No)", "alcohol"),
    ("음주(회/주)", "alcohol_freq"), ("1회 소주(병)", "alcohol_amt"), ("과거력 메모", "history"),
]
VISIT_COLS = [
    ("지역", "region"), ("No", "chart_no"), ("성명", "name"), ("진료일", "visit_date"), ("진료장소", "place"), ("혈압", "bp"),
    ("맥박", "pulse"), ("체온", "temp"), ("체중", "weight"), ("혈당", "glucose"), ("C/C", "cc"),
    ("P/I", "pi"), ("Imp", "imp"), ("경과·처치", "treatment"), ("처방", "rx_text"), ("진료과", "dept"), ("기록자", "writer"),
]


def rx_text(rows):
    lines = []
    for r in rows:
        parts = [r["drug"], r["dose"], r["freq"] and f"하루 {r['freq']}회", r["days"] and f"{r['days']}일"]
        lines.append(" ".join(p for p in parts if p))
    return "\n".join(lines)


def parse_rx_text(text):
    """엑셀의 처방 칸. 줄(또는 ;)마다 '약품명 용량 하루 N회 M일'."""
    rows = []
    for line in re.split(r"[\n;]+", str(text or "")):
        line = line.strip()
        if not line:
            continue
        freq = re.search(r"하루\s*(\S+?)회", line)
        days = re.search(r"(\d+)\s*일(?:분)?\s*$", line)
        name = line[:days.start()] if days else line
        name = re.sub(r"하루\s*\S+?회", "", name).strip()
        dose = re.search(r"\s([\d./]+\s*(?:정|캡슐|포|알|ml|mL|cc|T|C))$", name)
        if dose:
            name = name[:dose.start()].strip()
        rows.append({"drug": name, "dose": dose.group(1) if dose else "", "freq": freq.group(1) if freq else "",
                     "days": days.group(1) if days else ""})
    return rows


def age_at(patient, on):
    if patient["birth"]:
        b, d = dt.date.fromisoformat(patient["birth"]), dt.date.fromisoformat(on)
        return d.year - b.year - ((d.month, d.day) < (b.month, b.day))
    return int(patient["age"]) if patient["age"].isdigit() else None


def _period(start, end):
    patients, visits = db.all_records()
    byid = {p["id"]: p for p in patients}
    start, end = db.norm_date(start) or "0000", db.norm_date(end) or "9999"
    chosen = [v for v in visits if start <= v["visit_date"] <= end]
    return patients, visits, byid, chosen


def stats(start="", end=""):
    _, visits, byid, chosen = _period(start, end)
    first = {}
    for v in visits:
        first.setdefault(v["patient_id"], v["visit_date"])
    seen = {}
    for v in chosen:
        seen.setdefault(v["patient_id"], v)

    def top(values):
        return Counter(x or "(미기재)" for x in values).most_common(30)

    ages = []
    for pid, v in seen.items():
        a = age_at(byid[pid], v["visit_date"])
        ages.append("(미기재)" if a is None else "80세 이상" if a >= 80 else f"{a // 10 * 10}대")
    return {
        "visits": len(chosen),
        "patients": len(seen),
        "new_patients": len({(v["patient_id"]) for v in chosen if first[v["patient_id"]] == v["visit_date"]}),
        "tables": [
            ["날짜별 진료 건수", sorted(Counter(v["visit_date"] for v in chosen).items())],
            ["봉사 목록별 진료 건수", sorted(Counter(
                f"{v['visit_date'].replace('-', '.')} {byid[v['patient_id']]['region'] or '(지역 미지정)'}"
                for v in chosen).items(), reverse=True)],
            ["장소별 진료 건수", top(v["place"] for v in chosen)],
            ["국적별 환자 수", top(byid[p]["nationality"] for p in seen)],
            ["성별 환자 수", top(byid[p]["sex"] for p in seen)],
            ["연령대별 환자 수", sorted(Counter(ages).items())],
            ["Imp. (진단) 건수", top(v["imp"] for v in chosen)],
            ["처방 약품 건수", top_drugs(chosen)],
        ],
    }


def top_drugs(visits):
    return Counter(r["drug"] for v in visits for r in v["rx"]).most_common(50)


def _sheet(wb, title, headers, rows):
    ws = wb.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for line in ws.iter_rows():
        for cell in line:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # '=' 로 시작해도 수식이 되지 않게
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DCE6F2")
    for i, head in enumerate(headers, 1):
        wide = head in ("주소", "C/C", "P/I", "경과·처치", "처방", "과거력 메모")
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 36 if wide else 13
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def export_xlsx(start="", end=""):
    patients, _, byid, chosen = _period(start, end)
    ids = {v["patient_id"] for v in chosen}
    if start or end:
        patients = [p for p in patients if p["id"] in ids]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    def mark(p, k):
        if k in db.FLAGS:
            return "Y" if p[k] else ""
        if k in ("smoking", "alcohol"):
            return {"Y": "Yes", "N": "No"}.get(p[k], p[k])
        return p[k]
    _sheet(wb, "환자", [h for h, _ in PATIENT_COLS], [[mark(p, k) for _, k in PATIENT_COLS] for p in patients])
    rows = []
    for v in chosen:
        full = {**v, "region": byid[v["patient_id"]]["region"], "chart_no": byid[v["patient_id"]]["chart_no"], "name": byid[v["patient_id"]]["name"],
                "rx_text": rx_text(v["rx"])}
        rows.append([full[k] for _, k in VISIT_COLS])
    _sheet(wb, "진료", [h for h, _ in VISIT_COLS], rows)
    result = stats(start, end)
    summary = [["진료 건수", result["visits"]], ["환자 수", result["patients"]], ["신규 환자", result["new_patients"]]]
    for title, table in result["tables"]:
        summary += [["", ""], [title, ""]] + [list(row) for row in table]
    _sheet(wb, "통계", ["항목", "값"], summary).column_dimensions["A"].width = 30
    return _bytes(wb)


def import_template():
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    _sheet(wb, "환자", [h for h, _ in PATIENT_COLS], [])
    _sheet(wb, "진료", [h for h, _ in VISIT_COLS], [])
    return _bytes(wb)


def _rows(ws, cols):
    heads = [str(c.value or "").strip() for c in ws[1]]
    keys = dict(cols)
    for number, line in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        item = {}
        for head, value in zip(heads, line):
            if head in keys and value is not None:
                if isinstance(value, float) and value.is_integer():
                    value = int(value)
                item[keys[head]] = value if isinstance(value, dt.date) else str(value).strip()
        if any(str(v).strip() for v in item.values()):
            yield number, item


class _DryRun(Exception):
    pass


def import_xlsx(file, apply=False):
    """apply=False 면 검사만 하고 되돌린다. 오류가 하나라도 있으면 아무것도 저장하지 않는다."""
    wb = openpyxl.load_workbook(file, data_only=True)
    if "환자" not in wb.sheetnames and "진료" not in wb.sheetnames:
        raise db.Invalid("'환자' 또는 '진료' 시트가 없습니다. 입력 양식을 내려받아 사용해 주세요.")
    errors, added = [], {"patients": 0, "visits": 0, "skipped": 0}
    try:
        with db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            find = lambda item: con.execute("SELECT id, name FROM patients WHERE region=? AND chart_no=?", (
                db.norm_region(item.get("region")), item.get("chart_no", ""))).fetchone()
            if "환자" in wb.sheetnames:
                for n, item in _rows(wb["환자"], PATIENT_COLS):
                    try:
                        old = item.get("chart_no") and find(item)
                        if old:
                            if old["name"] != item.get("name"):
                                raise db.Invalid(f"No. {item['chart_no']} 은 이미 '{old['name']}' 환자 번호입니다.")
                            added["skipped"] += 1
                            continue
                        item["sex"] = item.get("sex", "").upper()[:1]
                        for k in ("smoking", "alcohol"):
                            item[k] = item.get(k, "").upper()[:1]
                        db.save_patient(item, con=con)
                        added["patients"] += 1
                    except db.Invalid as e:
                        errors.append(f"환자 시트 {n}행: {e}")
            if "진료" in wb.sheetnames:
                for n, item in _rows(wb["진료"], VISIT_COLS):
                    try:
                        patient = find(item)
                        if not patient:
                            raise db.Invalid(f"No. '{item.get('chart_no', '')}' 환자가 없습니다.")
                        if item.get("name") and item["name"] != patient["name"]:
                            raise db.Invalid(f"No. {item['chart_no']} 의 성명이 다릅니다 ({patient['name']}).")
                        date = db.norm_date(item.get("visit_date"), "진료일")
                        if not date:
                            raise db.Invalid("진료일이 비어 있습니다.")
                        item["visit_date"] = date
                        item["rx"] = parse_rx_text(item.get("rx_text"))
                        same = con.execute(
                            "SELECT 1 FROM visits WHERE patient_id=? AND visit_date=? AND cc=? AND treatment=?",
                            (patient["id"], date, item.get("cc", ""), item.get("treatment", ""))).fetchone()
                        if same:
                            added["skipped"] += 1
                            continue
                        db.save_visit(item, patient["id"], con=con)
                        added["visits"] += 1
                    except db.Invalid as e:
                        errors.append(f"진료 시트 {n}행: {e}")
            if errors or not apply:
                raise _DryRun
    except _DryRun:
        pass
    return {**added, "errors": errors[:100], "applied": apply and not errors}


# ── 진료기록부 (원본 워드 양식에 채우기) ─────────────────────────────

def _set(cell, text, size=10):
    """칸의 첫 문단에 값을 넣는다(양식의 정렬·여백 유지)."""
    p = cell.paragraphs[0]
    for r in list(p.runs):
        r._r.getparent().remove(r._r)
    p.add_run(str(text)).font.size = docx.shared.Pt(size)


def _line(paragraph, text):
    base = paragraph.runs[0]
    rpr = copy.deepcopy(base._r.rPr)
    for r in list(paragraph.runs):
        r._r.getparent().remove(r._r)
    run = paragraph.add_run(text)
    if rpr is not None:
        run._r.insert(0, rpr)


def _box(on):
    return "■" if on else "□"


def build_docx(pid):
    p = db.get_patient(pid)
    if not p:
        raise db.Invalid("환자를 찾을 수 없습니다.")
    visits = p["visits"]
    first = visits[0] if visits else {k: "" for k in db.VISIT_FIELDS} | {"rx": []}
    doc = docx.Document(TEMPLATE)

    y, m, d = (first["visit_date"].split("-") if first["visit_date"] else ("20    ", "    ", "    "))
    _line(doc.paragraphs[1], f"No. {p['chart_no']}\t진료장소 {first['place'] or p['region']}\t초진일 {y}년 {int(m) if m.strip() else m}월 "
                             f"{int(d) if d.strip() else d}일")

    info = doc.tables[0]
    _set(info.cell(0, 1), p["name"])
    _set(info.cell(0, 3), p["nationality"])
    _set(info.cell(0, 5), "Ⓜ / F" if p["sex"] == "M" else "M / Ⓕ" if p["sex"] == "F" else "M  /  F", 11)
    if p["birth"]:
        lines = info.cell(1, 1).paragraphs
        _line(lines[1], p["birth"].replace("-", " / "))
    age = age_at(p, first["visit_date"] or dt.date.today().isoformat())
    _set(info.cell(1, 3), "" if age is None else age)
    _set(info.cell(1, 5), p["job"])
    _set(info.cell(2, 1), p["address"])
    _set(info.cell(2, 5), p["phone"], 8.5)

    main = doc.tables[1]
    hist = main.cell(0, 1).paragraphs
    _line(hist[0], f"{_box(p['dm'])} D.M    {_box(p['htn'])} HTN    Ca.Hx: {p['ca_hx']}")
    _line(hist[1], f"Allergy( {_box(p['al_atopy'])}Atopy  {_box(p['al_asthma'])}Asthma  {_box(p['al_rhinitis'])}Rhinitis  "
                   f"Drug: {p['al_drug']}  Food: {p['al_food']} )  Others( {p['al_others']} )")
    s, a = p["smoking"], p["alcohol"]
    _line(hist[2], f"Smoking  {_box(s == 'N')} No,  {_box(s == 'Y')} Yes ( {p['smoking_amt']} 개비 / Day)")
    _line(hist[3], f"Alcohol  {_box(a == 'N')} No,  {_box(a == 'Y')} Yes ( {p['alcohol_freq']} 회 / Week, "
                   f"1회당 소주 양으로 {p['alcohol_amt']} 병)")
    if p["history"]:
        main.cell(0, 1).add_paragraph(p["history"])

    body = main.cell(1, 0).paragraphs  # C/C=0, P/I=5, Imp.=10
    for index, key in ((1, "cc"), (6, "pi")):
        if first[key]:
            _set_paragraph(body[index], first[key])
    if first["imp"]:
        _line(body[10], f"Imp.  {first['imp']}")
    vit = main.cell(1, 2).paragraphs
    _line(vit[0], f"B.P   {first['bp']} mmHg")
    _line(vit[1], f"Pulse   {first['pulse']} 회/min")
    _line(vit[2], f"Temp   {first['temp']} ℃")
    _line(vit[3], f"Weight   {first['weight']} Kg")
    _line(vit[4], f"S-glucose   {first['glucose']}")

    entries = []
    for i, v in enumerate(visits):
        parts = []
        if i:  # 재진은 그날 소견을 경과 칸에 함께 적는다
            vitals = [f"{n} {v[k]}" for n, k in (("BP", "bp"), ("PR", "pulse"), ("BT", "temp"),
                                                 ("Wt", "weight"), ("BST", "glucose"))
                      if v[k] and not any(x["visit_date"] == v["visit_date"] and x[k] == v[k] for x in visits[:i])]
            parts += [", ".join(vitals)]
            parts += [f"{n}) {v[k]}" for n, k in (("C/C", "cc"), ("P/I", "pi"), ("Imp", "imp")) if v[k]]
        parts += [v["treatment"], v["rx"] and "Rx) " + rx_text(v["rx"]).replace("\n", " / ")]
        entries.append((v["visit_date"][2:] + (f"\n[{v['dept']}]" if v["dept"] else ""), "\n".join(x for x in parts if x)))
    for i, (date, text) in enumerate(entries):
        row = 3 + i
        if row >= len(main.rows):
            main._tbl.append(copy.deepcopy(main.rows[-1]._tr))
            _set(main.cell(row, 1), "")
        _set(main.cell(row, 0), date)
        _set(main.cell(row, 1), text)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf, p


def _set_paragraph(paragraph, text):
    paragraph.add_run(text).font.size = docx.shared.Pt(10)


_word_lock = threading.Lock()


def build_pdf(pid):
    """이 PC의 Word 로 PDF 변환. Word 가 없으면 예외."""
    import pythoncom
    import win32com.client

    data, patient = build_docx(pid)
    with _word_lock, tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "r.docx", Path(tmp) / "r.pdf"
        src.write_bytes(data.getvalue())
        pythoncom.CoInitialize()
        try:
            word = win32com.client.DispatchEx("Word.Application")
            try:
                word.Visible = False
                word.DisplayAlerts = 0
                document = word.Documents.Open(str(src), False, True, False)
                document.ExportAsFixedFormat(str(dst), 17)
                document.Close(False)
            finally:
                word.Quit(False)
        finally:
            pythoncom.CoUninitialize()
        return io.BytesIO(dst.read_bytes()), patient
