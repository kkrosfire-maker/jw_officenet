"""신규 딜러 문의 PC 알림.

- 5분마다 확인해서 새 문의가 있으면 바로 알린다.
- 확인하지 않은 문의(관리자 화면에서 '연락 완료'를 누르지 않은 것)가 남아 있으면 1시간마다 다시 알린다.
- 건수만 받아 온다(이름·연락처는 관리자 화면에서만 본다).
- 하루 한 번(아침 6시 이후 처음 켜졌을 때) '정산·수수료 소식' 초안을 만들고(draft.py), 확인할 초안을 안내한다.
실행: pythonw alert.pyw   |   알림창 모양 확인: pythonw alert.pyw --test
"""
import json
import os
import socket
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser

import draft

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "https://mfbclctzkjdsrrsivlmg.supabase.co/rest/v1/rpc/inquiry_pending"
KEY = "sb_publishable_CKV18Z4BTPr0Z5huTM3d6A_xr07oeBc"  # 공개용 키
ADMIN = "https://jungwonunius.co.kr/admin.html"
CHECK_SEC = 5 * 60
REMIND_SEC = 60 * 60
TITLE = "신규 딜러 문의 알림"
DRAFT_HOUR = 6   # 이 시각 이후 처음 확인할 때 그날 초안을 만든다
DRAFT_TRIES = 3  # 인터넷 지연 등으로 실패하면 5분 뒤 다시 시도하는 횟수


def log(msg):
    with open(os.path.join(HERE, "draft.log"), "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M ") + msg + "\n")


def draft_job(today):
    """초안을 만들고 확인할 목록을 돌려준다. 다시 시도해야 하면 None."""
    state = draft.load_state()
    if state.get("tried_day") != today:
        state.update(tried_day=today, tries=0)
    state["tries"] += 1
    draft.save_state(state)
    failed = False
    try:
        if state.get("made") != today:
            title = draft.make_draft()
            log("초안: " + (title or "새 소식 없음"))
            state = draft.load_state()
            state["made"] = today
            draft.save_state(state)
    except Exception as e:
        log(f"초안 실패: {e}")
        failed = True
    if failed and state["tries"] < DRAFT_TRIES:
        return None
    try:
        return {"titles": draft.pending_drafts(), "failed": failed}
    except Exception as e:
        log(f"초안 목록 조회 실패: {e}")
        return None if state["tries"] < DRAFT_TRIES else {"titles": [], "failed": True}


def fetch():
    """확인 안 한 문의 {'count', 'last'}. 인터넷이 안 되면 None."""
    try:
        with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
            token = json.load(f)["token"]
        req = urllib.request.Request(URL, data=json.dumps({"token": token}).encode(), method="POST",
                                     headers={"apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.load(r)
    except Exception:
        return None


def should_alert(data, seen_last, alerted_at, now):
    """새 문의가 있거나, 안 본 문의가 남은 채 1시간이 지났으면 True."""
    if not data or not data.get("count"):
        return False
    return data["last"] > seen_last or now - alerted_at >= REMIND_SEC


class Alert:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = None
        self.seen_last = 0
        self.alerted_at = 0.0
        self.dwin = None
        self.worker = None
        self.result = None

    def show(self, count, on_close=None):
        if self.win and self.win.winfo_exists():
            self.win.destroy()
        w = self.win = tk.Toplevel(self.root)
        w.title(TITLE)
        w.configure(bg="#003C24")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        font = "맑은 고딕"
        tk.Label(w, text="확인하지 않은 딜러 문의", bg="#003C24", fg="#c8f169", font=(font, 11, "bold")).pack(pady=(20, 4))
        tk.Label(w, text=f"{count}건", bg="#003C24", fg="white", font=(font, 30, "bold")).pack()
        tk.Label(w, text="관리자 화면에서 '연락 완료'를 누르면 알림이 멈춥니다.", bg="#003C24", fg="white", font=(font, 9)).pack(pady=(6, 14))
        row = tk.Frame(w, bg="#003C24")
        row.pack(pady=(0, 20))

        def close():
            w.destroy()
            if on_close:
                on_close()

        tk.Button(row, text="관리자 화면 열기", bg="#c8f169", fg="#003C24", relief="flat", font=(font, 10, "bold"), padx=14, pady=6,
                  command=lambda: (webbrowser.open(ADMIN), close())).pack(side="left", padx=6)
        tk.Button(row, text="나중에", relief="flat", font=(font, 10), padx=14, pady=6, command=close).pack(side="left", padx=6)
        w.protocol("WM_DELETE_WINDOW", close)
        w.update_idletasks()
        width, height = 380, w.winfo_reqheight()
        w.geometry(f"{width}x{height}+{w.winfo_screenwidth() - width - 24}+{w.winfo_screenheight() - height - 90}")
        w.bell()

    def draft_tick(self):
        today = time.strftime("%Y-%m-%d")
        if (self.worker and self.worker.is_alive()) or time.localtime().tm_hour < DRAFT_HOUR or draft.load_state().get("shown") == today:
            return
        self.result = None
        self.worker = threading.Thread(target=lambda: setattr(self, "result", draft_job(today)), daemon=True)
        self.worker.start()
        self.root.after(3000, self.draft_wait, today)

    def draft_wait(self, today):
        if self.worker.is_alive():
            self.root.after(3000, self.draft_wait, today)
        elif self.result is not None:
            self.show_draft(self.result["titles"], self.result["failed"])
            state = draft.load_state()
            state["shown"] = today
            draft.save_state(state)

    def show_draft(self, titles, failed):
        if self.dwin and self.dwin.winfo_exists():
            self.dwin.destroy()
        w = self.dwin = tk.Toplevel(self.root)
        w.title("정산·수수료 소식 초안 확인")
        w.configure(bg="white")
        w.attributes("-topmost", True)
        w.resizable(False, False)
        font = "맑은 고딕"
        head = f"확인할 초안 {len(titles)}건" if titles else "오늘은 확인할 초안이 없습니다"
        tk.Label(w, text=head, bg="white", fg="#003C24", font=(font, 15, "bold")).pack(pady=(20, 8), padx=20)
        for t in titles[:5]:
            tk.Label(w, text="· " + t, bg="white", fg="#222", font=(font, 10), wraplength=370, justify="left", anchor="w").pack(fill="x", padx=24, pady=2)
        if failed:
            tk.Label(w, text="오늘 초안 만들기에 실패했습니다. draft.log 파일에 이유가 남아 있습니다.", bg="white", fg="#b42318",
                     font=(font, 9), wraplength=370).pack(padx=20, pady=(6, 0))
        if titles:
            tk.Label(w, text="원문과 대조한 뒤 관리자 화면의 '임시저장'에서 '공개하기'를 누르세요.", bg="white", fg="#666",
                     font=(font, 9), wraplength=370).pack(padx=20, pady=(10, 0))
        row = tk.Frame(w, bg="white")
        row.pack(pady=(14, 20))
        if titles:
            tk.Button(row, text="초안 확인하러 가기", bg="#003C24", fg="white", relief="flat", font=(font, 10, "bold"), padx=14, pady=6,
                      command=lambda: (webbrowser.open(ADMIN), w.destroy())).pack(side="left", padx=6)
        tk.Button(row, text="닫기", relief="flat", font=(font, 10), padx=14, pady=6, command=w.destroy).pack(side="left", padx=6)
        w.update_idletasks()
        width, height = 420, w.winfo_reqheight()
        w.geometry(f"{width}x{height}+{(w.winfo_screenwidth() - width) // 2}+{(w.winfo_screenheight() - height) // 2}")
        w.bell()

    def tick(self):
        self.draft_tick()
        data = fetch()
        now = time.time()
        if data and not data.get("count"):
            if self.win and self.win.winfo_exists():
                self.win.destroy()
        elif should_alert(data, self.seen_last, self.alerted_at, now):
            self.show(data["count"])
            self.seen_last, self.alerted_at = data["last"], now
        self.root.after(CHECK_SEC * 1000, self.tick)


def main():
    app = Alert()
    if "--test" in sys.argv:
        app.show(2, on_close=app.root.destroy)
    else:
        lock = socket.socket()  # 두 번 실행되지 않게
        try:
            lock.bind(("127.0.0.1", 47613))
        except OSError:
            return
        app.tick()
    app.root.mainloop()


if __name__ == "__main__":
    main()
