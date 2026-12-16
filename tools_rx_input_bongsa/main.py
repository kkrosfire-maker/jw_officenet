"""실행 창: 서버를 켜고 접속 주소를 보여준다. 창을 닫으면 서버도 꺼진다."""
import logging
import os
import socket
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

from werkzeug.serving import make_server

TEST = "--test" in sys.argv
if TEST and not getattr(sys, "frozen", False):  # 소스로 시험할 때도 exe 와 같은 자료를 본다
    os.environ.setdefault("BONGSA_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "dist", "data"))

import app as web
import db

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

    def refresh_address():
        ip = web.lan_ip()
        text = f"http://{ip}:{PORT}" if ip else "와이파이를 연결해 주세요"
        if entry.get() != text:
            entry.configure(state="normal")
            entry.delete(0, "end")
            entry.insert(0, text)
            entry.configure(state="readonly")
        root.after(5000, refresh_address)

    refresh_address()
    tk.Button(root, text="이 노트북에서 열기", font=("맑은 고딕", 12, "bold"), bg="#1f5fbf", fg="white",
              command=lambda: webbrowser.open(local)).pack(pady=12, ipadx=20, ipady=4)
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
