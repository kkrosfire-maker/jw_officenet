"""공지 URL 입력 -> 추출 -> (수정) -> 소식 발행 -> 메시지 작성(발송 직전에서 정지)."""
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext

# PyInstaller(onedir) 실행 시 Playwright 드라이버 경로 보정
if getattr(sys, "frozen", False):
    import playwright as _pw

    _internal = Path(sys.executable).parent / "_internal"
    _pw.__file__ = str(_internal / "playwright" / "__init__.py")
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(os.environ["LOCALAPPDATA"]) / "ms-playwright"))

from PIL import Image, ImageTk

import alert_view
import extract
import kakao_biz
import learn
from paths import DATA_DIR as HERE

DEFAULT_URL = "https://pf.kakao.com/_tMlMX/"
ICON = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "app.ico")


def _crisp_taskbar_icon(win, ico):
    """tkinter iconbitmap은 32/16px만 등록해 작업표시줄(24px)에서 흐려진다.
    ICO에서 작업표시줄 크기 프레임을 직접 읽어 창에 등록한다."""
    try:
        import ctypes
        win.update_idletasks()
        u = ctypes.windll.user32
        u.LoadImageW.restype = ctypes.c_void_p
        u.GetParent.restype = ctypes.c_void_p
        u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        hwnd = u.GetParent(win.winfo_id()) or win.winfo_id()
        scale = max(1.0, win.winfo_fpixels("1i") / 96)
        big = u.LoadImageW(None, str(ico), 1, round(24 * scale), round(24 * scale), 0x10)
        small = u.LoadImageW(None, str(ico), 1, 16, 16, 0x10)
        if big:
            u.SendMessageW(hwnd, 0x80, 1, big)
        if small:
            u.SendMessageW(hwnd, 0x80, 0, small)
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("카카오 공지 자동 발행")
        self.geometry("760x780")
        try:
            self.iconbitmap(default=ICON)
            _crisp_taskbar_icon(self, ICON)
        except tk.TclError:
            pass
        self.q: queue.Queue = queue.Queue()
        self.info: dict | None = None
        self.image_urls: list[str] = []
        self.image_paths: list[str] = []
        self._thumbs: list = []
        self.shown = ""
        self.alert: alert_view.AlertPanel | None = None
        self._narrow = 0
        self.left = tk.Frame(self, width=760)  # 문제 약 확인 칸은 이 오른쪽에 붙는다
        self.left.pack(side="left", fill="both", expand=True)
        self.left.pack_propagate(False)

        top = tk.Frame(self.left)
        top.pack(fill="x", padx=10, pady=8)
        tk.Label(top, text="공지 URL").pack(side="left")
        self.url = tk.Entry(top)
        self.url.pack(side="left", fill="x", expand=True, padx=6)
        self.url.focus_set()
        self.url.bind("<Return>", lambda e: self.on_extract())
        self.url.bind("<KP_Enter>", lambda e: self.on_extract())  # 숫자 키패드 엔터
        self.btn_extract = tk.Button(top, text="1. 추출", width=10, command=self.on_extract)
        self.btn_extract.pack(side="left")

        # 하단 우측: 새화면 / 끝내기 (창이 작아져도 보이도록 먼저 아래에 배치)
        bottom = tk.Frame(self.left)
        bottom.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        tk.Button(bottom, text="끝내기", width=10, command=self.on_quit).pack(side="right")
        tk.Button(bottom, text="새화면", width=10, command=self.on_reset).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", lambda e: self.on_quit())

        head = tk.Frame(self.left)
        head.pack(fill="x", padx=10, pady=(10, 6))
        tk.Label(head, text="발췌문 (불필요한 부분을 지운 뒤 '학습'을 누르면 기억합니다)", anchor="w").pack(side="left")
        tk.Button(head, text="학습수정", width=8, command=self.open_rules).pack(side="right")
        tk.Button(head, text="학습", width=8, command=self.on_learn).pack(side="right", padx=(0, 4))
        self.body = scrolledtext.ScrolledText(self.left, height=12, font=("맑은 고딕", 10))
        self.body.pack(fill="both", expand=True, padx=10)
        meta_row = tk.Frame(self.left)
        meta_row.pack(fill="x", padx=10, pady=(6, 10))
        self.count = tk.Label(meta_row, text="", anchor="e", font=("맑은 고딕", 10, "bold"))
        self.count.pack(side="right")
        self.meta = tk.Label(meta_row, text="", anchor="w", fg="#555")
        self.meta.pack(side="left", fill="x", expand=True)
        self.body.bind("<<Modified>>", self.on_body_change)

        image_head = tk.Frame(self.left)
        image_head.pack(fill="x", padx=10, pady=(0, 4))
        tk.Label(image_head, text="이미지 (클릭하면 크게 보기)", anchor="w").pack(side="left")
        self.btn_alert = tk.Button(image_head, text="문제 약 확인", state="disabled", command=self.on_alert)
        self.btn_alert.pack(side="right")
        strip = tk.Frame(self.left)
        strip.pack(fill="x", padx=10)
        self.canvas = tk.Canvas(strip, height=112, highlightthickness=0)
        sb = tk.Scrollbar(strip, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=sb.set)
        self.canvas.pack(fill="x")
        sb.pack(fill="x")
        self.thumb_row = tk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.thumb_row, anchor="nw")
        self.thumb_row.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))

        self.btn_run = tk.Button(self.left, text="2. 소식 발행 + 메시지 작성 (발송 직전까지)", state="disabled",
                                 command=self.on_run, height=2, bg="#fee500")
        self.btn_run.pack(fill="x", padx=10, pady=14)

        tk.Label(self.left, text="진행 로그", anchor="w").pack(fill="x", padx=10, pady=(0, 4))
        self.log = scrolledtext.ScrolledText(self.left, height=9, state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", padx=10, pady=(0, 6))
        self.after(150, self.pump)

    # --- 글자수: 300자 제한은 인사말·마무리 문구까지 합친 메시지 전체 기준
    def msg_len(self) -> int:
        body = self.body.get("1.0", "end").strip()
        date = self.info["date"] if self.info else "00/00"
        return len(kakao_biz.build_message(date, body))

    def on_body_change(self, _e=None):
        self.body.edit_modified(False)
        if not self.body.get("1.0", "end").strip():
            return self.count.config(text="")
        n, lim = self.msg_len(), kakao_biz.MSG_LIMIT
        over = n > lim
        self.count.config(text=f"메시지 {n}/{lim}자" + (f" ({n - lim}자 초과)" if over else ""),
                          fg="#d00000" if over else "#1a7f37")

    # --- 새화면 / 끝내기
    def on_reset(self):
        """입력·추출 결과·로그를 비우고 처음 상태로 돌린다."""
        if str(self.btn_extract["state"]) == "disabled":
            return messagebox.showinfo("새화면", "작업이 진행 중입니다. 끝난 뒤에 눌러 주세요.", parent=self)
        self.close_alert()
        self.info = None
        self.image_urls, self.image_paths = [], []
        self.shown = ""
        self.url.delete(0, "end")
        self.body.delete("1.0", "end")
        self.meta.config(text="")
        self.count.config(text="")
        for w in self.thumb_row.winfo_children():
            w.destroy()
        self._thumbs.clear()
        self.canvas.xview_moveto(0)
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")
        self.btn_extract.config(state="normal")
        self.btn_run.config(state="disabled")
        self.btn_alert.config(state="disabled")
        self.url.focus_set()

    def on_quit(self):
        # 확인 버튼이 기본 선택이라 창이 뜬 상태에서 엔터를 치면 바로 종료된다.
        if messagebox.askokcancel("종료", "종료할까요?", default="ok", parent=self):
            self.destroy()

    # --- 로그/스레드 유틸
    def say(self, msg: str):
        self.q.put(("log", msg))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.log.config(state="normal")
                    self.log.insert("end", val + "\n")
                    self.log.see("end")
                    self.log.config(state="disabled")
                elif kind == "extracted":
                    self.info, self.image_urls, self.image_paths = val
                    self.show_thumbs()
                    self.body.delete("1.0", "end")
                    self.shown = kakao_biz.blocks(self.info["body"])
                    self.body.insert("1.0", self.shown)
                    self.meta.config(text=f"날짜 {self.info['date']}  |  제목 {self.info['title']}  |  이미지 {len(self.image_urls)}장")
                    self.btn_run.config(state="normal")
                    self.btn_alert.config(state="normal" if self.image_paths else "disabled")
                    self.btn_extract.config(state="normal")
                    self.close_alert()  # 앞 공지의 결과는 닫고
                    if self.image_paths:
                        self.on_alert()  # 버튼 없이 바로 읽는다
                elif kind == "done":
                    self.lift()
                    self.attributes("-topmost", True)
                    self.attributes("-topmost", False)
                    messagebox.showinfo("완료", val, parent=self)
                elif kind == "ask":
                    style, title, msg, clip, ev, box = val
                    if clip:
                        self.clipboard_clear()
                        self.clipboard_append(clip)
                    self.lift()
                    ask = messagebox.askyesno if style == "yesno" else messagebox.askokcancel
                    box["ok"] = ask(title, msg, parent=self)
                    ev.set()
                elif kind == "enable":
                    self.btn_extract.config(state="normal")
                    self.btn_run.config(state="normal" if self.info else "disabled")
        except queue.Empty:
            pass
        self.after(150, self.pump)

    # --- 학습: 추출된 발췌문 vs 현재 편집본
    def on_learn(self):
        if not self.info:
            return messagebox.showinfo("학습", "먼저 공지를 추출해 주세요.", parent=self)
        learned = learn.learn(self.shown, self.body.get("1.0", "end").strip())
        if not learned:
            return messagebox.showinfo("학습", "추출된 발췌문에서 바뀐 부분이 없습니다.", parent=self)
        self.shown = self.body.get("1.0", "end").strip()
        for msg in learned:
            self.say(f"[{msg}]")
        messagebox.showinfo("학습", f"{len(learned)}건 학습했습니다.", parent=self)

    # --- 학습 규칙 관리
    def open_rules(self):
        win = tk.Toplevel(self)
        win.title("학습 (선택 후 삭제)")
        lb = tk.Listbox(win, width=90, height=14, selectmode="extended")
        lb.pack(padx=8, pady=8, fill="both", expand=True)
        items: list[tuple[str, str]] = []

        def refresh():
            lb.delete(0, "end")
            items.clear()
            r = learn.load()
            for src, dst in r["replace"].items():
                items.append(("replace", src))
                lb.insert("end", f"수정  {src}  →  {dst}")
            for ln in r["drop"]:
                items.append(("drop", ln))
                lb.insert("end", f"삭제  {ln}")

        def delete():
            for i in reversed(lb.curselection()):
                learn.delete_rule(*items[i])
            refresh()

        tk.Button(win, text="선택 삭제", command=delete).pack(pady=(0, 8))
        refresh()

    # --- 문제 약 확인
    def on_alert(self):
        if self.alert is None:
            self.widen()
        else:
            self.alert.destroy()
        self.alert = alert_view.AlertPanel(self, self.image_paths, self.body.get("1.0", "end").strip(),
                                           self.info["date"])
        self.alert.pack(side="left", fill="both", expand=True)

    def close_alert(self):
        if self.alert is None:
            return
        self.alert.destroy()
        self.alert = None
        self.left.pack_configure(fill="both", expand=True)
        if self.state() != "zoomed":
            self.geometry(f"{self._narrow}x{self.winfo_height()}")

    def widen(self):
        """본 창을 오른쪽으로 넓혀 문제 약 확인 칸 자리를 만든다. 화면을 넘으면 왼쪽으로 옮긴다."""
        self.update_idletasks()
        self._narrow = self.winfo_width()
        zoomed = self.state() == "zoomed"
        left = 760 if zoomed else self._narrow
        self.left.config(width=left)
        self.left.pack_configure(fill="y", expand=False)
        if zoomed:
            return
        screen = self.winfo_screenwidth()
        total = min(left + alert_view.AlertPanel.width_for(self), screen - 16)
        x = max(0, min(self.winfo_x(), screen - total - 16))
        self.geometry(f"{total}x{self.winfo_height()}+{x}+{self.winfo_y()}")

    # --- 섬네일
    def show_thumbs(self):
        for w in self.thumb_row.winfo_children():
            w.destroy()
        self._thumbs.clear()
        for i, path in enumerate(self.image_paths, 1):
            try:
                im = Image.open(path)
                im.thumbnail((140, 100))
                ph = ImageTk.PhotoImage(im)
            except Exception:
                continue
            self._thumbs.append(ph)
            lb = tk.Label(self.thumb_row, image=ph, relief="solid", bd=1, cursor="hand2")
            lb.pack(side="left", padx=3, pady=3)
            lb.bind("<Button-1>", lambda e, p=path, n=i: self.open_full(p, n))

    def open_full(self, path, n):
        """크게 보기. 좌우 삼각형(평소 반투명, 마우스 가까이 가면 선명)이나 ←/→ 키로 이전/다음 사진."""
        paths = self.image_paths
        win = tk.Toplevel(self)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        cv = tk.Canvas(win, highlightthickness=0, bd=0, cursor="hand2")
        cv.pack()
        st = {"i": n - 1, "ph": None, "w": 0, "h": 0}
        NEAR = 110  # 화살표 중심에서 이 거리(px) 안이면 선명해진다

        def arrow_center(side):
            return (44 if side < 0 else st["w"] - 44), st["h"] // 2

        def draw_arrows(mx=None, my=None):
            cv.delete("arrow")
            if len(paths) < 2:
                return
            for side in (-1, 1):
                cx, cy = arrow_center(side)
                near = mx is not None and abs(mx - cx) < NEAR and abs(my - cy) < NEAR * 1.5
                tip = cx + side * 18
                pts = [tip, cy, cx - side * 14, cy - 30, cx - side * 14, cy + 30]
                kw = {} if near else {"stipple": "gray50"}
                cv.create_polygon(pts, fill="white" if near else "#dddddd", outline="#333333" if near else "",
                                  width=2, tags="arrow", **kw)

        def show(i):
            st["i"] = i % len(paths)
            im = Image.open(paths[st["i"]])
            im.thumbnail((int(sw * 0.9), int(sh * 0.85)))
            st["ph"] = ImageTk.PhotoImage(im)
            st["w"], st["h"] = im.size
            cv.config(width=st["w"], height=st["h"])
            cv.delete("all")
            cv.create_image(0, 0, image=st["ph"], anchor="nw")
            win.title(f"이미지 {st['i'] + 1}/{len(paths)}  (◀ ▶ 또는 ←/→ 키로 넘기기, Esc로 닫기)")
            draw_arrows()

        def hit(e):
            for side in (-1, 1):
                cx, cy = arrow_center(side)
                if abs(e.x - cx) < NEAR * 0.5 and abs(e.y - cy) < NEAR * 0.75:
                    return side
            return 0

        def on_click(e):
            side = hit(e) if len(paths) > 1 else 0
            if side:
                show(st["i"] + side)
            else:
                win.destroy()

        cv.bind("<Motion>", lambda e: draw_arrows(e.x, e.y))
        cv.bind("<Leave>", lambda e: draw_arrows())
        cv.bind("<Button-1>", on_click)
        win.bind("<Left>", lambda e: show(st["i"] - 1))
        win.bind("<Right>", lambda e: show(st["i"] + 1))
        win.bind("<Escape>", lambda e: win.destroy())
        show(n - 1)
        win.focus_set()

    # --- 1단계: 추출
    def on_extract(self):
        if str(self.btn_extract["state"]) == "disabled":  # 엔터 키로 중복 실행 방지
            return
        url = self.url.get().strip()
        if url.isdigit():  # 글 번호만 입력한 경우
            url = DEFAULT_URL + url
        if not url.startswith("http"):
            return messagebox.showwarning("URL", "공지 URL을 입력해 주세요.")
        self.btn_extract.config(state="disabled")
        self.btn_run.config(state="disabled")
        self.btn_alert.config(state="disabled")
        threading.Thread(target=self._extract, args=(url,), daemon=True).start()

    def _extract(self, url):
        try:
            self.say("페이지 불러오는 중...")
            post = extract.fetch_post(url)
            info = extract.extract_text(post)
            imgs = extract.extract_images(post)
            if not info["body"] or not info["date"]:
                raise RuntimeError("발췌문 또는 날짜를 찾지 못했습니다. 공지 URL이 맞는지 확인해 주세요.")
            info["body"], applied = learn.apply(info["body"])
            for a in applied:
                self.say(f"[학습 적용] {a}")
            out = os.path.join(HERE, "downloads", info["date"].replace("/", ""))
            self.say("이미지 다운로드 중...")
            paths = extract.download_images(imgs, out)
            self.say(f"추출 완료: {info['date']} / 이미지 {len(paths)}장 -> {out}")
            self.q.put(("extracted", (info, imgs, paths)))
        except Exception as e:
            self.say(f"[오류] {e}")
            self.q.put(("enable", None))

    # --- 2단계: 발행 + 메시지
    def on_run(self):
        body = self.body.get("1.0", "end").strip()
        date = self.info["date"]
        n, lim = self.msg_len(), kakao_biz.MSG_LIMIT
        if n > lim:  # 소식만 발행되고 메시지에서 멈추는 일이 없게 미리 막는다
            return messagebox.showwarning(
                "글자수 초과", f"메시지가 {n}자로 {lim}자를 {n - lim}자 넘습니다.\n발췌문을 줄인 뒤 다시 눌러 주세요.", parent=self)
        if not messagebox.askyesno(
            "소식 발행 확인",
            f"'{date} 공지사항' 소식을 채널에 실제로 발행합니다.\n(친구들에게 공개됩니다)\n\n계속할까요?",
        ):
            return
        self.btn_extract.config(state="disabled")
        self.btn_run.config(state="disabled")
        threading.Thread(target=self._run, args=(date, body, list(self.image_paths)), daemon=True).start()

    # --- 작업 스레드 -> 사용자에게 묻기 (대화상자는 메인 스레드에서 띄운다)
    def ask(self, style: str, title: str, msg: str, clip: str | None = None) -> bool:
        ev, box = threading.Event(), {}
        self.q.put(("ask", (style, title, msg, clip, ev, box)))
        ev.wait()
        return bool(box.get("ok"))

    def guard(self, name, how, err, clip):
        """자동 진행이 막힌 단계를 사용자가 브라우저에서 직접 하도록 안내하고, 끝나면 이어간다."""
        self.say(f"[막힘] '{name}' 단계를 자동으로 못 했습니다: {first_line(err)}")
        self.say(f"   화면 기록 저장: {kakao_biz.DEBUG_DIR}")
        ok = self.ask("okcancel", "직접 처리 필요",
                      f"카카오 화면이 바뀌어 '{name}' 단계를 자동으로 못 했습니다.\n\n"
                      f"브라우저에서 직접 해 주세요:\n{how}\n\n"
                      "다 하셨으면 [확인] → 다음 단계부터 다시 자동으로 진행합니다.\n"
                      "그만두려면 [취소].", clip)
        if not ok:
            raise RuntimeError(f"'{name}' 단계에서 중단했습니다.")
        self.say(f"   → '{name}' 직접 처리 완료, 이어서 진행합니다.")

    def _publish(self, page, date, body, paths, guard):
        """소식이 없으면 발행한다. guard 가 있으면(보이는 창) 막힌 단계는 사용자에게 맡긴다."""
        self.say("소식 발행 확인 중...")
        try:
            exists = kakao_biz.has_post(page, date)
        except Exception as e:
            kakao_biz.save_debug(page, "소식 목록 확인", e)
            if guard is None:
                raise
            self.say(f"[막힘] 소식 목록을 자동으로 확인하지 못했습니다: {first_line(e)}")
            exists = self.ask("yesno", "소식 목록 확인",
                              f"브라우저에서 '내 소식' 목록을 봐 주세요.\n\n'{date} 공지사항' 소식이 이미 있나요?\n\n"
                              "[예] 있음 → 발행 건너뜀\n[아니오] 없음 → 발행 진행")
        if exists:
            self.say(f"이미 '{date} 공지사항' 소식이 있어 발행을 건너뜁니다.")
            return
        self.say("소식 발행 중...")
        kakao_biz.write_post(page, date, body, paths, submit=True, guard=guard)
        self.say("소식 발행 완료")

    def _run(self, date, body, paths):
        from playwright.sync_api import sync_playwright

        def visible_page():
            c = kakao_biz.open_context(p, headless=False)
            return c, (c.pages[0] if c.pages else c.new_page())

        try:
            with sync_playwright() as p:
                # 소식 발행은 숨김(headless)으로 처리. 로그인이 풀렸거나 막히면 보이는 창으로 전환.
                ctx = kakao_biz.open_context(p, headless=True)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                visible = False
                if not kakao_biz.is_logged_in(page):
                    ctx.close()
                    ctx, page = visible_page()
                    visible = True
                    self.say("로그인이 필요합니다. 열린 창에서 로그인해 주세요. (최대 5분 대기)")
                    page.goto("https://business.kakao.com/")
                    page.wait_for_url("**/space/**", timeout=300000)
                if visible:
                    self._publish(page, date, body, paths, guard=self.guard)
                else:
                    try:
                        self._publish(page, date, body, paths, guard=None)
                    except Exception as e:
                        # 숨김 창에선 사용자가 손댈 수 없으니 보이는 창으로 다시 연다.
                        # 이미 등록까지 됐을 수 있으므로 _publish 가 목록부터 다시 확인한다(중복 발행 방지).
                        self.say(f"[막힘] 소식 발행 중 문제: {first_line(e)}")
                        self.say(f"   화면 기록 저장: {kakao_biz.DEBUG_DIR}")
                        self.say("   보이는 창으로 다시 열어 이어서 진행합니다...")
                        ctx.close()
                        ctx, page = visible_page()
                        visible = True
                        self._publish(page, date, body, paths, guard=self.guard)
                # 발송 전 직접 확인해야 하므로 메시지 작성부터는 보이는 창으로 연다.
                if not visible:
                    ctx.close()
                    ctx, page = visible_page()
                self.say("메시지 작성 중...")
                while True:
                    try:
                        kakao_biz.write_message(page, date, body, guard=self.guard)
                        break
                    except Exception as e:
                        if not page.is_closed() or not self.ask(
                                "yesno", "브라우저 창이 닫힘",
                                "메시지 작성 중에 브라우저 창이 닫혔습니다.\n\n"
                                "[예] 창을 다시 열어 메시지 작성부터 이어서 진행\n[아니오] 그만두기"):
                            raise
                        ctx.close()
                        ctx, page = visible_page()
                        self.say("창을 다시 열어 메시지를 작성합니다...")
                self.say("✔ 메시지 작성 완료. 브라우저에서 내용을 확인하고 '다음'으로 진행해 발송하세요.")
                self.say("   (창을 닫으면 종료됩니다)")
                self.q.put(("done", "완료되었습니다.\n\n열려 있는 브라우저에서 내용을 확인하고\n'다음'으로 진행해 발송해 주세요."))
                ctx.wait_for_event("close", timeout=0)
        except Exception as e:
            self.say(f"[오류] {first_line(e)}")
            self.say(f"   화면 기록 폴더: {kakao_biz.DEBUG_DIR}")
        finally:
            self.q.put(("enable", None))


def first_line(e: Exception) -> str:
    """Playwright 오류는 호출 로그가 길게 붙으므로 첫 줄만 보여 준다 (전체는 debug 폴더에)."""
    return (str(e).strip().splitlines() or [type(e).__name__])[0]


def selftest() -> None:
    """빌드 확인용: 샘플 공지를 추출해 결과를 selftest.txt 에 기록한다."""
    out = os.path.join(os.path.dirname(sys.executable if getattr(sys, "frozen", False) else __file__), "selftest.txt")
    try:
        post = extract.fetch_post("https://pf.kakao.com/_tMlMX/114907486")
        info = extract.extract_text(post)
        res = f"OK {info['date']} / 이미지 {len(extract.extract_images(post))}장 / 데이터폴더 {HERE}\n{info['body']}"
        linked, months = alert_view.alerts.load_lines()
        res += f"\n문제 약 확인: 처방 {len(linked)}줄 {months} / claude {alert_view.alerts._claude()}"
    except Exception as e:  # noqa: BLE001
        res = f"FAIL {type(e).__name__}: {e}"
    with open(out, "w", encoding="utf-8") as f:
        f.write(res)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        App().mainloop()
