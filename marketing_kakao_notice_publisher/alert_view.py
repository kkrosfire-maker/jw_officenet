"""'문제 약 확인' 화면(본 창 오른쪽에 붙는 칸). 계산과 문구는 alerts 에만 둔다."""
import os
import threading
import tkinter as tk
from tkinter import font as tkfont, messagebox, ttk

import alerts

COPY = "복사"
OFF, ON = "☐", "☑"
# 열 열쇠 → (제목, 기본 폭: 한글 글자 수)
HEADS = {"check": (OFF, 1.5), "issue": ("구분", 5), "name": ("제품", 8), "effective": ("적용/입고", 12),
         "who": ("담당자", 5), "copy": ("", 3)}
FONT = ("맑은 고딕", 10)
# 탭 열쇠, 이름, 보여 줄 열
TABS = (("call", "연락 필요", ("check", "issue", "name", "effective", "who", "copy")),
        ("none", "대상 없음", ("check", "issue", "name", "effective")),
        ("news", "프로모션·신제품", ("check", "issue", "name", "effective", "copy")))


def _name(item: dict) -> str:
    """회사 열이 없으므로, 품목명이 없는 줄(회사 전체)에는 회사를 적는다."""
    if item["product"]:
        return item["product"]
    return f"{item['company']} {'' if alerts.is_news(item) else '전 품목'}".strip()


class AlertPanel(tk.Frame):
    def __init__(self, app, image_paths: list[str], body: str, date: str):
        super().__init__(app)
        self.app, self.paths, self.body_text, self.date = app, list(image_paths), body, date
        self.items: list[dict] = []
        self.linked, self.months, self.hits = None, [], []
        self.trees, self.rows = {}, {}
        self.sort = {key: ("issue", False) for key, _, _ in TABS}  # (열, 거꾸로)

        tk.Label(self, text=f"문제 약 확인 — {date}", anchor="w", font=("맑은 고딕", 12, "bold")).pack(
            fill="x", padx=10, pady=(8, 0))
        self.status = tk.Label(self, anchor="w", fg="#555")
        self.status.pack(fill="x", padx=10, pady=(2, 6))

        # 아래쪽부터 배치해야 창이 낮아도 버튼이 가려지지 않는다
        tools = tk.Frame(self)
        tools.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        bottom = tk.Frame(self)
        bottom.pack(side="bottom", fill="x", padx=10, pady=4)
        tk.Label(bottom, text="담당자").pack(side="left")
        self.who = ttk.Combobox(bottom, state="readonly", width=12)
        self.who.pack(side="left", padx=6)
        tk.Button(bottom, text="전체 안내 문구 복사", command=self.on_copy_dealer).pack(side="left")
        tk.Button(bottom, text="프로모션·신제품 복사", command=self.on_copy_news).pack(side="left", padx=6)
        self.btn_reread = tk.Button(tools, text="다시 읽기", command=lambda: self.start(force=True))
        self.btn_reread.pack(side="right")
        tk.Button(tools, text="전체 요약 복사", command=self.on_copy_all).pack(side="right", padx=6)
        tk.Button(tools, text="선택 복사", command=self.on_copy_checked).pack(side="right")

        detail = tk.Frame(self)
        detail.pack(side="bottom", fill="x", padx=10, pady=(6, 4))
        tk.Button(detail, text="원본 보기", command=self.on_image).pack(side="right", anchor="n", padx=(6, 0))
        self.detail = tk.Text(detail, height=11, width=20, font=FONT, wrap="word", bg="#f7f7f7",
                              relief="flat", padx=8, pady=6, state="disabled")
        self.detail.pack(side="left", fill="x", expand=True)

        ttk.Style(self).configure("Alert.Treeview", rowheight=28, font=FONT)
        self.book = ttk.Notebook(self)
        self.book.pack(fill="both", expand=True, padx=10)
        for tab, label, columns in TABS:
            self._make_tab(tab, label, columns)
        self.book.bind("<<NotebookTabChanged>>", lambda e: self.on_select(self.current()))
        self.start()

    @staticmethod
    def column_width(widget, key) -> int:
        return int(tkfont.Font(widget, font=FONT).measure("가") * HEADS[key][1]) + 12

    @classmethod
    def width_for(cls, widget) -> int:
        """가장 열이 많은 탭이 딱 들어가는 칸 폭(스크롤바·여백 포함)."""
        return sum(cls.column_width(widget, key) for key in HEADS) + 45

    def _make_tab(self, tab, label, columns):
        page = tk.Frame(self.book)
        self.book.add(page, text=f"  {label}  ")
        tree = ttk.Treeview(page, columns=columns, show="headings", selectmode="browse", style="Alert.Treeview")
        bar = ttk.Scrollbar(page, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        for key in columns:
            tree.column(key, width=self.column_width(self, key), anchor="center" if key in ("check", "who", "copy") else "w",
                        stretch=False)  # 정해 준 폭을 지킨다(경계를 끌면 넓어진다)
        tree.tag_configure("call", background="#fff3b0")
        tree.tag_configure("none", foreground="#808080")
        tree.bind("<<TreeviewSelect>>", lambda e: self.on_select(tab))
        tree.bind("<ButtonRelease-1>", lambda e: self.on_click(tab, e))
        tree.bind("<Motion>", lambda e: tree.configure(cursor="hand2" if self._cell(tree, e)[1] else ""))
        self.trees[tab] = tree
        self._headings(tab)

    # --- 읽기 (작업 스레드, 결과는 메인 스레드에서 확인)
    def start(self, force=False):
        self.btn_reread.config(state="disabled")
        self.status.config(text=f"이미지 {len(self.paths)}장을 읽는 중입니다... (보통 1분 안쪽)")
        result = {}

        def work():
            try:
                items = alerts.read_notice(self.paths, self.body_text, force=force)
                linked, months = alerts.load_lines()
                result["ok"] = (items, linked, months)
            except Exception as e:  # noqa: BLE001
                result["error"] = e

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        def poll():
            if not self.winfo_exists():  # 읽는 중에 새화면을 눌렀다
                return
            if thread.is_alive():
                return self.app.after(200, poll)
            self.btn_reread.config(state="normal")
            if "error" in result:
                self.status.config(text=f"[오류] {result['error']}")
                return
            self.items, self.linked, self.months = result["ok"]
            self.refresh()

        self.app.after(200, poll)

    # --- 표 채우기
    def refresh(self):
        self.hits = alerts.find(self.items, self.linked)
        rows = {tab: [] for tab, _, _ in TABS}
        for hit in self.hits:
            base = {"issue": hit.item["issue"], "name": _name(hit.item), "effective": hit.item["effective"],
                    "who": "", "check": OFF, "copy": COPY, "hit": hit}
            if alerts.is_news(hit.item):
                rows["news"].append(base)
            elif hit.managers:
                rows["call"] += [{**base, "who": who} for who in alerts.dealers([hit])]  # 담당자마다 한 줄
            else:
                rows["none"].append(base)
        for index, (tab, label, _) in enumerate(TABS):
            self.rows[tab] = rows[tab]
            self.book.tab(index, text=f"  {label} {len(rows[tab])}  ")
            self._fill(tab)
            self._headings(tab)

        names = alerts.dealers(self.hits)
        self.who.config(values=names)
        self.who.set(names[0] if names else "")
        self.status.config(text=f"처방 자료 {self.months[0]} ~ {self.months[-1]}  |  제목 칸을 누르면 정렬됩니다.")
        first = next((i for i, (tab, _, _) in enumerate(TABS) if rows[tab]), 0)
        self.book.select(first)
        self.on_select(TABS[first][0])

    def _fill(self, tab):
        tree, (column, reverse) = self.trees[tab], self.sort[tab]
        tree.delete(*tree.get_children())
        order = sorted(range(len(self.rows[tab])), key=lambda i: self.rows[tab][i]["name"])
        order.sort(key=lambda i: self.rows[tab][i][column], reverse=reverse)
        for i in order:
            tree.insert("", "end", iid=str(i), values=[self.rows[tab][i][c] for c in tree["columns"]], tags=(tab,))
        if order:
            tree.selection_set(str(order[0]))

    def _headings(self, tab):
        column, reverse = self.sort[tab]
        for key in self.trees[tab]["columns"]:
            if key == "check":  # 제목 칸의 네모는 전체 선택/해제
                text = ON if self._all_checked(tab) else OFF
                self.trees[tab].heading(key, text=text, command=lambda: self.on_check_all(tab))
                continue
            mark = (" ▼" if reverse else " ▲") if key == column else ""
            command = "" if key == "copy" else (lambda k=key: self.on_sort(tab, k))
            self.trees[tab].heading(key, text=HEADS[key][0] + mark, command=command)

    # --- 체크
    def _all_checked(self, tab) -> bool:
        rows = self.rows.get(tab)
        return bool(rows) and all(r["check"] == ON for r in rows)

    def on_check_all(self, tab):
        mark = OFF if self._all_checked(tab) else ON
        for i, row in enumerate(self.rows.get(tab, [])):
            row["check"] = mark
            self.trees[tab].set(str(i), "check", mark)
        self._headings(tab)

    def on_check(self, tab, iid):
        row = self.rows[tab][int(iid)]
        row["check"] = OFF if row["check"] == ON else ON
        self.trees[tab].set(iid, "check", row["check"])
        self._headings(tab)

    def on_sort(self, tab, column):
        now, reverse = self.sort[tab]
        self.sort[tab] = (column, not reverse if now == column else False)
        self._headings(tab)
        if tab in self.rows:
            self._fill(tab)

    # --- 선택한 줄
    def current(self) -> str:
        return TABS[self.book.index("current")][0]

    def selected(self, tab):
        sel = self.trees[tab].selection()
        return self.rows[tab][int(sel[0])] if sel and tab in self.rows else None

    def on_select(self, tab):
        if tab != self.current() or tab not in self.rows:
            return
        row = self.selected(tab)
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", alerts.detail(row["hit"], row["who"], self.months) if row else "해당하는 항목이 없습니다.")
        self.detail.config(state="disabled")

    def on_image(self):
        row = self.selected(self.current())
        names = [os.path.basename(p) for p in self.paths]
        if row is None or row["hit"].item["image"] not in names:
            return messagebox.showinfo("원본 보기", "이미지에서 읽은 항목을 선택해 주세요.", parent=self.app)
        i = names.index(row["hit"].item["image"])
        self.app.open_full(self.paths[i], i + 1)

    # --- 복사
    @staticmethod
    def _cell(tree, event):
        """마우스가 누를 수 있는 칸(체크·복사) 위에 있으면 (줄 번호, 열)."""
        row, column = tree.identify_row(event.y), tree.identify_column(event.x)
        if not row or not column or tree.identify_region(event.x, event.y) != "cell":
            return "", ""
        key = tree["columns"][int(column[1:]) - 1]
        return (row, key) if key in ("check", "copy") else ("", "")

    def on_click(self, tab, event):
        tree = self.trees[tab]
        iid, key = self._cell(tree, event)
        if key == "check":
            return self.on_check(tab, iid)
        if not iid:
            return
        row = self.rows[tab][int(iid)]
        self._copy(alerts.compose([(row["hit"], row["who"])], self.date),
                   f"{row['name']} 안내 문구" + (f" ({row['who']})" if row["who"] else ""))
        tree.set(iid, "copy", "✔")
        self.app.after(1500, lambda: tree.winfo_exists() and tree.exists(iid) and tree.set(iid, "copy", COPY))

    def _copy(self, text, what):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.config(text=f"복사했습니다: {what}")

    def on_copy_dealer(self):
        who = self.who.get()
        if who:
            self._copy(alerts.message(self.hits, who, self.date), f"{who} 전체 안내 문구")

    def on_copy_news(self):
        if not self.rows.get("news"):
            return self._say("복사할 프로모션·신제품이 없습니다.")
        self._copy(alerts.news_message(self.hits, self.date), "프로모션·신제품 안내")

    def on_copy_checked(self):
        """세 탭에서 체크한 것을 화면에 보이는 순서대로."""
        entries = [(self.rows[tab][int(i)]["hit"], self.rows[tab][int(i)]["who"])
                   for tab, _, _ in TABS if tab in self.rows
                   for i in self.trees[tab].get_children() if self.rows[tab][int(i)]["check"] == ON]
        if not entries:
            return self._say("체크한 품목이 없습니다.")
        self._copy(alerts.compose(entries, self.date), f"선택한 {len(entries)}건")

    def _say(self, text):
        self.status.config(text=text)

    def on_copy_all(self):
        if self.linked is not None:
            self._copy(alerts.summary(self.hits, self.months), "전체 요약")
