"""실행 창: 서버를 켜고 접속 주소를 보여준다. 창을 닫으면 서버도 꺼진다."""
import logging
import os
import socket
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

import segno
from werkzeug.serving import make_server

TEST = "--test" in sys.argv
if TEST and not getattr(sys, "frozen", False):  # 소스로 시험할 때도 exe 와 같은 자료를 본다
    os.environ.setdefault("BONGSA_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "data"))

import app as web
import db
import firewall

PORT = 5070


def port_in_use():
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def run_test():
    """시험용: 서버 창·비밀번호 없이, 이 PC 에서만 접속."""
    if not port_in_use():
        application = web.create_app(test=True)
        logging.basicConfig(filename=db.DATA_DIR / "server.log", level=logging.ERROR, encoding="utf-8")
        server = make_server("127.0.0.1", PORT, application, threaded=True)
        threading.Timer(0.5, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
        server.serve_forever()
    else:
        webbrowser.open(f"http://127.0.0.1:{PORT}")


def main():
    root = tk.Tk()
    root.title(f"진료기록 서버 v{web.VERSION}")
    local = f"http://127.0.0.1:{PORT}"
    if port_in_use():
        root.withdraw()
        webbrowser.open(local)
        messagebox.showinfo("진료기록", "이미 실행 중입니다. 브라우저를 열었습니다.")
        return
    try:
        application = web.create_app()
        db.DATA_DIR.mkdir(exist_ok=True)
        logging.basicConfig(filename=db.DATA_DIR / "server.log", level=logging.ERROR, encoding="utf-8")
        server = make_server("0.0.0.0", PORT, application, threaded=True)
    except Exception as e:
        root.withdraw()
        messagebox.showerror("진료기록", f"서버를 켤 수 없습니다.\n{e}")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()

    tk.Label(root, text="다른 기기(같은 와이파이)에서 접속할 주소", font=("맑은 고딕", 11)).pack(padx=30, pady=(18, 4))
    entry = tk.Entry(root, font=("Consolas", 18, "bold"), justify="center", width=28)
    entry.pack(padx=30)
    qr = tk.Canvas(root, width=0, height=0, bg="white", highlightthickness=0)
    qr.pack(pady=(10, 2))
    qr_hint = tk.Label(root, text="휴대폰 카메라로 QR 코드를 비추면 접속됩니다.", font=("맑은 고딕", 9))
    qr_hint.pack()

    def draw_qr(url):
        qr.delete("all")
        if not url:
            qr.configure(width=0, height=0)
            return
        rows = list(segno.make(url, micro=False).matrix_iter(border=4))
        cell = max(3, round(root.winfo_fpixels("1i") / 20))  # 화면 배율에 맞춘 점 크기
        qr.configure(width=len(rows) * cell, height=len(rows) * cell)
        for y, row in enumerate(rows):
            for x, dark in enumerate(row):
                if dark:
                    qr.create_rectangle(x * cell, y * cell, (x + 1) * cell, (y + 1) * cell, fill="black", width=0)

    def refresh_address():
        ip = web.lan_ip()
        text = f"http://{ip}:{PORT}" if ip else "와이파이를 연결해 주세요"
        if entry.get() != text:
            entry.configure(state="normal")
            entry.delete(0, "end")
            entry.insert(0, text)
            entry.configure(state="readonly")
            draw_qr(text if ip else "")
        root.after(5000, refresh_address)

    refresh_address()
    tk.Button(root, text="이 노트북에서 열기", font=("맑은 고딕", 12, "bold"), bg="#1f5fbf", fg="white",
              command=lambda: webbrowser.open(local)).pack(pady=12, ipadx=20, ipady=4)
    status = tk.Label(root, font=("맑은 고딕", 10, "bold"))
    status.pack()

    def request_allow():
        if not firewall.allow(PORT):
            messagebox.showwarning("진료기록", "방화벽 설정이 취소되었습니다.\n확인 창에서 '예'를 눌러야 합니다.")

    allow_button = tk.Button(root, text="다른 기기 접속 허용 (방화벽 설정)", font=("맑은 고딕", 10), command=request_allow)
    allow_button.pack(pady=(4, 12), ipadx=8)

    def refresh_firewall():
        try:
            ok = firewall.allowed()
        except OSError:
            ok = False
        status.configure(text="방화벽: 다른 기기 접속 허용됨" if ok else "방화벽: 허용 설정이 필요합니다",
                         fg="#1a7f37" if ok else "#c0392b")
        allow_button.configure(state="disabled" if ok else "normal")
        root.after(2000, refresh_firewall)

    refresh_firewall()
    tk.Label(root, text="이 창을 닫으면 다른 기기에서 접속할 수 없습니다.\n환자 정보가 있으니 공용 와이파이에서는 사용하지 마세요.",
             font=("맑은 고딕", 9), fg="#a33").pack(padx=30, pady=(0, 14))

    def close():
        if messagebox.askyesno("종료", "서버를 종료할까요?"):
            server.shutdown()
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    webbrowser.open(local)
    root.mainloop()


if __name__ == "__main__":
    run_test() if TEST else main()
