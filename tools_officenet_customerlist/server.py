# 로컬 도우미 서버: 화면(index.html) 제공 + docx를 바탕화면에 저장 + Word로 PDF 변환
import os, re, sys, subprocess, json, threading
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import roomlib
import officeboard
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("JW_PORT", "8771"))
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
LOCK = threading.Lock()   # Word 변환은 한 번에 하나씩

def safe(name):
    name = re.sub(r'[\/:*?"<>|\r\n]+', "", name).strip().rstrip(".")
    return name or "전대차계약서"

def free_path(base, ext):
    p = os.path.join(DESKTOP, base + ext); n = 2
    while True:
        try:
            if not os.path.exists(p): return p
            with open(p, "ab"): pass          # 다른 프로그램이 열어둔 파일이면 PermissionError
            return p
        except PermissionError:
            p = os.path.join(DESKTOP, f"{base}({n}){ext}"); n += 1

def _parse_pdf(data):
    import pdfplumber, io, re
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)

    def last_find(pat):
        ms = re.findall(pat, text)
        return ms[-1].strip() if ms else ""

    def parse_date(raw):
        m = re.search(r'(\d{2,4})\s*년\s*(\d+)\s*월\s*(\d+)\s*일', raw)
        if not m: return ""
        y = "20" + m.group(1) if len(m.group(1)) == 2 else m.group(1)
        return f"{y}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    def norm_name(s):
        # pdfplumber이 좁은 열에서 한글 사이에 공백을 삽입하는 경우 제거
        return re.sub(r'(?<=[가-힣])\s+(?=[가-힣])', '', s.strip())

    # 계약 종류: "임대료 선납"은 비상주 전용
    is_virtual = "임대료 선납" in text or "비상주" in text

    # 호실
    room_m = re.search(r'([A-Z]\d{2,3}(?:\(\d+\))?)\s*호', text)
    room = room_m.group(1) if room_m else ""

    # 전화·이메일·사업자번호: 甲(전대인) 다음에 乙(전차인) 정보가 나오므로 마지막 값이 고객 것
    phones = re.findall(r'(010[\s\-]?\d{4}[\s\-]?\d{4})', text)   # 계좌번호 오인 방지: 010 고정
    phone  = phones[-1] if phones else ""
    emails = re.findall(r'([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})', text)
    email  = emails[-1] if emails else ""
    # 사업자번호·법인/주민번호: 마지막 "상 호" 이후(= 乙 블록)만 본다. 개인은 사업자번호가 비어 있어 전체에서 찾으면 甲 것을 집어옴
    sang = list(re.finditer(r'상\s*호\s', text))
    tail = text[sang[-1].start():] if sang else text
    biznos = re.findall(r'(\d{3}-\d{2}-\d{5})', tail)
    bizNo  = biznos[-1] if biznos else ""
    corpnos = re.findall(r'(\d{6}-\d{7})', tail)
    corpNo = corpnos[-1] if corpnos else ""
    is_corp = bool(re.search(r'법인\s*등록\s*번호\s*\d{6}-\d{7}', tail))

    # 상호·대표: PDF에서 레이블이 "상 호", "대 표"처럼 띄워져 추출됨 → \s* 로 대응
    # 개인은 "상 호 주민등록번호 …"(상호 칸 비어 있음), "대 표 홍길동 사업자등록번호"(번호 칸 비어 있음) 형태 → 라벨 앞에서 끊는다
    LBL = r'(?:\s+|^)(?:사업자\s*등록\s*번호|법인\s*등록\s*번호|주민\s*등록\s*번호)'
    def after_label(label):
        ms = re.findall(label + r'\s+([^\n]*)', text)
        v = re.split(LBL, ms[-1])[0] if ms else ""
        return norm_name(v) if not re.match(LBL.replace(r'(?:\s+|^)', ''), v.strip()) else ""
    company = after_label(r'상\s*호')
    rep     = after_label(r'대\s*표')

    # 주소: 마지막 "주 소" 항목이 고객(乙) 주소
    addr_ms = re.findall(r'주\s*소\s+([^\n]+)', text)
    addr    = addr_ms[-1].strip() if addr_ms else ""

    # 날짜: 중복 제거 없이 순서 유지 → [0]=시작, [1]=종료, [-1]=작성일
    date_strs = [d for raw in re.findall(r'\d{2,4}\s*년\s*\d+\s*월\s*\d+\s*일', text)
                 for d in [parse_date(raw)] if d]
    start = date_strs[0] if len(date_strs) > 0 else ""
    end   = date_strs[1] if len(date_strs) > 1 else ""
    sign  = date_strs[-1] if date_strs else ""

    months_m = re.search(r'(\d+)\s*개월', text)
    months = int(months_m.group(1)) if months_m else 12

    r = dict(type="virtual" if is_virtual else "resident", corp=is_corp,
             room=room, phone=phone, email=email, bizNo=bizNo, corpNo=corpNo,
             rep=rep, company=company, addr=addr, start=start, end=end, sign=sign, months=months)

    if is_virtual:
        r["prepaid"] = "임대료 선납" in text
    else:
        payDay_m = re.search(r'매월\s*(\d+)\s*일', text)
        r["payDay"] = payDay_m.group(1) if payDay_m else ""
        fee_ms = re.findall(r'\(\s*\\\s*([\d,]+)\s*\)', text)   # ( \ 100,000 ) 형태
        r["stdFee"]  = fee_ms[0].replace(",","") if len(fee_ms) > 0 else ""
        r["discFee"] = fee_ms[1].replace(",","") if len(fee_ms) > 1 else ""
        dep_m = re.search(r'보증금[^\n]*([\d,]+)', text)
        r["deposit"] = dep_m.group(1).replace(",","") if dep_m else ""
    return r

ThreadingHTTPServer.allow_reuse_address = False   # Windows에서 중복 실행(포트 공유) 방지
class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=HERE, **k)
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header("Cache-Control", "no-store"); super().end_headers()
    def reply(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/api/ping": return self.reply(200, {"ok": True, "desktop": DESKTOP, "dir": HERE})
        if u.path == "/api/quit":      # 다른 폴더(옛 버전)의 서버가 새 서버에게 자리를 비켜줄 때 사용
            self.reply(200, {"ok": True}); threading.Timer(0.3, lambda: os._exit(0)).start(); return
        if u.path == "/api/pick":
            try:
                kind = "pdf" if q.get("kind", ["pdf"])[0] == "pdf" else "docx"
                r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(HERE, "pick_save.py"), DESKTOP, safe(q.get("name", [""])[0]), kind],
                                   capture_output=True, timeout=600, creationflags=0x08000000)
                path = r.stdout.decode("utf-8", "replace").strip()
                if r.returncode != 0: return self.reply(200, {"ok": False, "error": (r.stderr or b"").decode("utf-8", "replace")[-200:]})
                return self.reply(200, {"ok": True, "path": path})
            except Exception as e:
                return self.reply(200, {"ok": False, "error": str(e)})
        if u.path == "/api/open-xlsx":
            try:
                if not os.path.exists(roomlib.XLSX): return self.reply(200, {"ok": False, "error": "엑셀 파일을 찾을 수 없어요: " + roomlib.XLSX})
                os.startfile(roomlib.XLSX)
                return self.reply(200, {"ok": True, "path": roomlib.XLSX})
            except Exception as e:
                return self.reply(200, {"ok": False, "error": str(e)})
        if u.path in ("/api/room", "/api/room-check"):
            try:
                st = roomlib.read_master()
                if u.path == "/api/room": return self.reply(200, {"ok": True, "room": roomlib.next_room(st["active"])})
                return self.reply(200, {"ok": True, "room": roomlib.resolve_room(q.get("room", [""])[0], st["active"])})
            except Exception as e:
                return self.reply(200, {"ok": False, "error": "고객list 엑셀을 읽지 못했어요: " + str(e)})
        return super().do_GET()
    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/api/register":
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8"))
                act = body.pop("action", "check")
                with LOCK: res = {"check": roomlib.check, "insert": roomlib.insert, "update": roomlib.update, "remove": roomlib.remove}[act](body)
                return self.reply(200, dict(res, ok=True))
            except Exception as e:
                return self.reply(500, {"ok": False, "error": "고객list 처리 실패: " + str(e)})
        if u.path in ("/api/ob", "/api/ob-password"):
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8"))
                if u.path == "/api/ob-password":
                    officeboard.save_password(body.get("password", ""))
                    officeboard.Client().login(wake_secs=100)           # 맞는 비밀번호인지 바로 확인
                    return self.reply(200, {"ok": True})
                act = body.pop("action", "check")
                with LOCK: res = {"check": officeboard.check, "insert": officeboard.insert, "update": officeboard.update, "remove": officeboard.remove}[act](body)
                return self.reply(200, dict(res, ok=True))
            except officeboard.NeedPassword as e:
                return self.reply(200, {"ok": False, "needPassword": True, "error": str(e)})
            except Exception as e:
                return self.reply(200, {"ok": False, "error": "officeboard 처리 실패: " + str(e)})
        if u.path == "/api/load-pdf":
            try:
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                return self.reply(200, dict(_parse_pdf(data), ok=True))
            except ImportError:
                return self.reply(200, {"ok": False, "error": "pdfplumber가 설치되지 않았어요. 설치.bat 을 다시 실행해 주세요."})
            except Exception as e:
                return self.reply(200, {"ok": False, "error": "PDF 읽기 실패: " + str(e)})
        if u.path not in ("/api/docx", "/api/pdf"): return self.reply(404, {"ok": False, "error": "없는 주소"})
        try:
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            base = safe(unquote(q.get("name", [""])[0]))
            chosen = q.get("path", [""])[0]
            if chosen:
                chosen = os.path.normpath(chosen)
                if not os.path.isdir(os.path.dirname(chosen)): return self.reply(500, {"ok": False, "error": "저장 폴더가 없어요: " + os.path.dirname(chosen)})
                docx = os.path.splitext(chosen)[0] + ".docx"
            else:
                docx = free_path(base, ".docx")
            with open(docx, "wb") as f: f.write(data)
            res = {"ok": True, "docx": docx}
            if u.path == "/api/pdf":
                with LOCK:
                    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                        os.path.join(HERE, "docx_to_pdf.ps1"), docx],
                                       capture_output=True, timeout=180, creationflags=0x08000000)
                pdf = os.path.splitext(docx)[0] + ".pdf"
                if r.returncode != 0 or not os.path.exists(pdf):
                    err = (r.stderr or r.stdout).decode("utf-8", "replace")[-300:]
                    return self.reply(500, {"ok": False, "docx": docx, "error": "Word PDF 변환 실패: " + err})
                res["pdf"] = pdf
            self.reply(200, res)
        except Exception as e:
            self.reply(500, {"ok": False, "error": str(e)})

def _stop_old():
    """같은 포트에 다른 폴더의 서버가 떠 있으면(옛 버전) 종료시킨다. 같은 폴더면 False."""
    import urllib.request, time
    try:
        j = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/ping", timeout=2))
        if os.path.normcase(j.get("dir", "")) == os.path.normcase(HERE): return False
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/quit", timeout=2).read(); time.sleep(1.2); return True
    except Exception:
        return False

if __name__ == "__main__":
    for attempt in range(2):
        try:
            ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
        except OSError:
            if attempt == 0 and _stop_old(): continue
            sys.exit(0)   # 이미 실행 중
