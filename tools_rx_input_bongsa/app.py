"""웹 서버(Flask). 노트북에서 실행하고 같은 와이파이의 기기가 브라우저로 접속한다."""
import secrets
import socket
import time
import zipfile

from flask import Flask, jsonify, request, send_file, session
from werkzeug.security import check_password_hash, generate_password_hash

import db
import reports

VERSION = "1.5"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
LOCAL = ("127.0.0.1", "::1")


def lan_ip():
    """지금 연결된 와이파이/랜의 내부 IP. 연결이 없으면 ''. 바뀔 수 있으므로 매번 새로 확인한다."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # 실제 전송 없음. 내부망 IP 확인용
        ip = s.getsockname()[0]
        return "" if ip.startswith(("127.", "0.")) else ip
    except OSError:
        return ""
    finally:
        s.close()


def create_app(test=False):
    """test=True 면 비밀번호 없이 열린다. main.py 가 이 PC 에서만 접속되게 띄운다."""
    db.init()
    db.backup()
    app = Flask(__name__, static_folder=str(db.RES_DIR / "static"), static_url_path="/static")
    key = db.get_setting("secret_key")
    if not key:
        key = secrets.token_hex(32)
        db.set_setting("secret_key", key)
    app.secret_key = key
    app.config.update(SESSION_COOKIE_SAMESITE="Strict", MAX_CONTENT_LENGTH=100 * 1024 * 1024)
    app.json.ensure_ascii = False

    @app.before_request
    def guard():
        open_paths = ("/", "/api/state", "/api/login", "/api/setup")
        if request.path.startswith("/static/") or request.path in open_paths:
            return None
        if not (test or session.get("ok")):
            return jsonify(error="로그인이 필요합니다."), 401
        return None

    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(db.Invalid)
    def invalid(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(db.Conflict)
    def conflict(e):
        return jsonify(error=str(e)), 409

    @app.errorhandler(413)
    def too_large(e):
        return jsonify(error="파일이 너무 큽니다. 한 번에 100MB 까지 올릴 수 있습니다."), 413

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise db.Invalid("잘못된 요청입니다.")
        return data

    def address():
        ip = lan_ip()
        return f"http://{ip}:{request.environ['SERVER_PORT']}" if ip else ""

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/state")
    def state():
        return jsonify(version=VERSION, ready=test or bool(db.get_setting("password")),
                       login=test or bool(session.get("ok")), local=request.remote_addr in LOCAL,
                       address="" if test else address(), test=test)

    @app.post("/api/setup")
    def setup():
        if db.get_setting("password"):
            raise db.Invalid("이미 비밀번호가 설정되어 있습니다.")
        if request.remote_addr not in LOCAL:
            raise db.Invalid("처음 비밀번호는 서버 노트북에서 설정해 주세요.")
        password = str(body().get("password") or "")
        if len(password) < 4:
            raise db.Invalid("비밀번호는 4자 이상이어야 합니다.")
        db.set_setting("password", generate_password_hash(password))
        session["ok"] = True
        return jsonify(ok=True)

    @app.post("/api/login")
    def login():
        stored = db.get_setting("password")
        if not stored or not check_password_hash(stored, str(body().get("password") or "")):
            time.sleep(1.5)
            raise db.Invalid("비밀번호가 맞지 않습니다.")
        session["ok"] = True
        return jsonify(ok=True)

    @app.post("/api/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/patients")
    def patients():
        return jsonify(db.search(request.args.get("q", "")))

    @app.get("/api/lists")
    def lists():
        return jsonify(db.lists())

    @app.post("/api/outings")
    def add_outing():
        data = body()
        return jsonify(id=db.add_outing(data.get("date"), data.get("region")))

    @app.delete("/api/outings/<int:oid>")
    def delete_outing(oid):
        db.delete_outing(oid)
        return jsonify(ok=True)

    @app.post("/api/outings/<int:oid>/patients/<int:pid>")
    def attend(oid, pid):
        db.attend(oid, pid)
        return jsonify(ok=True)

    @app.delete("/api/outings/<int:oid>/patients/<int:pid>")
    def unattend(oid, pid):
        db.unattend(oid, pid)
        return jsonify(ok=True)

    @app.get("/api/suggest")
    def suggest():
        return jsonify(db.suggestions())

    @app.get("/api/patients/<int:pid>")
    def patient(pid):
        found = db.get_patient(pid)
        if not found:
            return jsonify(error="환자를 찾을 수 없습니다."), 404
        return jsonify(found)

    @app.post("/api/patients")
    def add_patient():
        return jsonify(id=db.save_patient(body()))

    @app.put("/api/patients/<int:pid>")
    def edit_patient(pid):
        db.save_patient(body(), pid)
        return jsonify(id=pid)

    @app.post("/api/patients/<int:pid>/visits")
    def add_visit(pid):
        if not db.get_patient(pid):
            raise db.Invalid("환자를 찾을 수 없습니다.")
        return jsonify(id=db.save_visit(body(), pid))

    @app.put("/api/patients/<int:pid>/visits/<int:vid>")
    def edit_visit(pid, vid):
        db.save_visit(body(), pid, vid)
        return jsonify(id=vid)

    @app.delete("/api/visits/<int:vid>")
    def delete_visit(vid):
        with db.connect() as con:
            con.execute("DELETE FROM visits WHERE id=?", (vid,))
        return jsonify(ok=True)

    @app.delete("/api/patients/<int:pid>")
    def delete_patient(pid):
        db.delete_patient(pid)
        return jsonify(ok=True)

    @app.get("/api/exams")
    def exams():
        return jsonify(db.exams())

    @app.post("/api/patients/<int:pid>/exams")
    def add_exam(pid):
        return jsonify(id=db.add_exam(pid, request.form, request.files.getlist("files")))

    @app.delete("/api/exams/<int:eid>")
    def delete_exam(eid):
        db.delete_exam(eid)
        return jsonify(ok=True)

    @app.get("/exam-file/<int:fid>")
    def exam_file(fid):
        path, name, mime = db.exam_file(fid)
        response = send_file(path, mimetype=mime, download_name=name)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/stats")
    def stats():
        return jsonify(reports.stats(request.args.get("start", ""), request.args.get("end", "")))

    @app.get("/api/export")
    def export():
        data = reports.export_xlsx(request.args.get("start", ""), request.args.get("end", ""))
        return send_file(data, mimetype=XLSX, as_attachment=True,
                         download_name=f"진료기록_{time.strftime('%y%m%d_%H%M')}.xlsx")

    @app.get("/api/import-template")
    def template():
        return send_file(reports.import_template(), mimetype=XLSX, as_attachment=True,
                         download_name="진료기록_입력양식.xlsx")

    @app.post("/api/import")
    def do_import():
        file = request.files.get("file")
        if not file:
            raise db.Invalid("파일을 선택해 주세요.")
        apply = request.form.get("apply") == "1"
        if apply:
            db.backup()
        try:
            return jsonify(reports.import_xlsx(file, apply))
        except zipfile.BadZipFile:
            raise db.Invalid("엑셀(.xlsx) 파일이 아닙니다.")

    @app.get("/print/<int:pid>")
    def print_record(pid):
        try:
            data, p = reports.build_pdf(pid)
        except db.Invalid:
            raise
        except Exception:
            app.logger.exception("PDF 변환 실패")
            data, p = reports.build_docx(pid)
            return send_file(data, mimetype=DOCX, as_attachment=True,
                             download_name=f"진료기록부_{p['chart_no']}_{p['name']}.docx")
        return send_file(data, mimetype="application/pdf",
                         download_name=f"진료기록부_{p['chart_no']}_{p['name']}.pdf")

    @app.get("/word/<int:pid>")
    def word_record(pid):
        data, p = reports.build_docx(pid)
        return send_file(data, mimetype=DOCX, as_attachment=True,
                         download_name=f"진료기록부_{p['chart_no']}_{p['name']}.docx")

    return app
