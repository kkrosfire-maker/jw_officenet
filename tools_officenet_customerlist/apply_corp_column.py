# 통합본 엑셀에 '개인/법인' 열을 추가한다. 원본은 건드리지 않고 사본(dst)에 적용 후 기존 값과 대조.
# 사용: python apply_corp_column.py 원본.xlsx 결과.xlsx
import os, re, shutil, sys

HEAD = "개인/법인"
VIEWS = {"상주": "Z", "비상주": "U"}          # 삽입 후 '행' 도우미 열 위치
CHANGED = ["고객마스터", "상주", "비상주"]

def classify(biz, company):
    """사업자번호 가운데 2자리 → 업체명 표시 순. 판단 못 하면 빈칸(추측 금지)."""
    d = re.sub(r"\D", "", str(biz or ""))
    if len(d) == 10:
        mid = int(d[3:5])
        if 81 <= mid <= 88: return "법인", "사업자번호"
        if 1 <= mid <= 79 or 90 <= mid <= 99: return "개인", "사업자번호"
    if re.search(r"주식회사|\(주\)|㈜|유한회사|유한책임회사|법인", str(company or "")): return "법인", "업체명"
    return "", ""

def snapshot(wb):
    out = {}
    for ws in wb.Worksheets:
        u = ws.UsedRange
        last = ws.Cells(u.Row + u.Rows.Count - 1, u.Column + u.Columns.Count - 1)
        v = ws.Range(ws.Cells(1, 1), last).Value2
        out[ws.Name] = [list(r) for r in v] if isinstance(v, tuple) else [[v]]
    return out

def addr(r, c):
    s = ""; c += 1
    while c: c, m = divmod(c - 1, 26); s = chr(65 + m) + s
    return f"{s}{r + 1}"

def main(src, dst):
    import win32com.client
    src, dst = os.path.abspath(src), os.path.abspath(dst)
    if src == dst: sys.exit("원본과 결과 경로가 같습니다.")
    shutil.copyfile(src, dst)
    xl = win32com.client.DispatchEx("Excel.Application")
    xl.Visible = False; xl.DisplayAlerts = False
    wb = None; done = False
    try:
        wb = xl.Workbooks.Open(dst)
        m = wb.Worksheets("고객마스터")
        if m.Range("C4").Value == HEAD: sys.exit("이미 '개인/법인' 열이 있습니다.")
        if (m.Range("B4").Value, m.Range("C4").Value, m.Range("D4").Value) != ("구분", "호실", "업체명"):
            sys.exit("고객마스터 열 구성이 예상과 다릅니다. 중단합니다.")
        for n in VIEWS:
            if wb.Worksheets(n).Range("C4").Value != "업체명": sys.exit(f"{n} 탭 열 구성이 예상과 다릅니다. 중단합니다.")
        xl.CalculateFull()
        before = snapshot(wb)

        # 틀 고정은 고정 영역 안에 삽입하면 Excel 이 알아서 넓힘
        # 1) 고객마스터: 구분 오른쪽에 삽입
        m.Columns("C").Insert()
        m.Range("C4").Value = HEAD
        m.Columns("C").ColumnWidth = 10
        dv = m.Range("C5:C300").Validation
        dv.Delete(); dv.Add(3, 1, 1, "개인,법인")
        count = {}; unknown = []
        for r in range(5, 301):
            num = m.Range(f"A{r}").Value
            if not num: continue
            kind, why = classify(m.Range(f"J{r}").Value, m.Range(f"E{r}").Value)
            m.Range(f"C{r}").Value = kind or None
            count[(kind or "확인필요", why)] = count.get((kind or "확인필요", why), 0) + 1
            if not kind: unknown.append((num, m.Range(f"B{r}").Value, m.Range(f"D{r}").Value, m.Range(f"E{r}").Value, m.Range(f"M{r}").Value))

        # 2) 상주·비상주 보기 탭: 업체명 앞에 삽입
        for n, h in VIEWS.items():
            ws = wb.Worksheets(n)
            ws.Columns("C").Insert()
            ws.Range("C4").Value = HEAD
            ws.Columns("C").ColumnWidth = 10
            ws.Range("C5:C300").Formula = (f'=IF(${h}5="","",IF(INDEX(고객마스터!$C:$C,${h}5)="","",'
                                           f'INDEX(고객마스터!$C:$C,${h}5)))')

        # 3) 열 문자가 적힌 안내문 갱신
        for n in ("상주", "비상주", "사용안내"):
            for cell in wb.Worksheets(n).UsedRange.Cells:
                t = cell.Value
                if cell.HasFormula or not isinstance(t, str): continue
                new = t.replace("A~N열", "A~O열").replace("J열을 숨기거나", "K열을 숨기거나").replace("구분·상태·VAT", "구분·개인/법인·상태·VAT")
                if new != t: cell.Value = new

        # 4) 검증: 새 열을 빼면 기존 값이 그대로여야 함
        xl.CalculateFull()
        after = snapshot(wb)
        diffs = []
        for name, old in before.items():
            new = after[name]
            if name in CHANGED: new = [r[:2] + r[3:] for r in new]
            for i in range(max(len(old), len(new))):
                a = old[i] if i < len(old) else []
                b = new[i] if i < len(new) else []
                for j in range(max(len(a), len(b))):
                    x = a[j] if j < len(a) else None
                    y = b[j] if j < len(b) else None
                    if (x if x != "" else None) != (y if y != "" else None): diffs.append((name, addr(i, j), x, y))
        wb.Save(); done = True
    finally:
        if wb is not None: wb.Close(False)
        xl.Quit()
        if not done and os.path.exists(dst): os.remove(dst)

    print("분류:", {f"{k}({w})" if w else k: v for (k, w), v in count.items()})
    print("기존 값 차이:", len(diffs))
    for d in diffs: print("  ", d[0], d[1], repr(d[2])[:70], "->", repr(d[3])[:70])
    print("확인필요 목록:")
    for u in unknown: print("  ", *u[:4], sep=" | ")

if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit("사용: python apply_corp_column.py 원본.xlsx 결과.xlsx")
    main(sys.argv[1], sys.argv[2])
