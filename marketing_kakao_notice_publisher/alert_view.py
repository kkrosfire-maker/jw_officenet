"""'문제 약 확인' 창. 계산은 alerts 에만 둔다."""
import os
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

import alerts

COLUMNS = (("issue", "구분", 90), ("company", "회사", 100), ("product", "제품", 190),
           ("code", "보험코드", 80), ("effective", "적용/입고", 140), ("who", "연락할 담당자", 260))


class AlertWindow(tk.Toplevel):
    def __init__(self, app, image_paths: list[str], body: str, date: str):
        super().__init__(app)
        self.app, self.paths, self.body_text, self.date = app, list(image_paths), body, date
        self.folder = os.path.dirname(self.paths[0])
        self.title(f"문제 약 확인 — {date}")
        self.geometry("900x720")
        self.items: list[dict] = []
        self.linked, self.months, self.hits = None, [], []

        self.status = tk.Label(self, anchor="w", fg="#555")
        self.status.pack(fill="x", padx=10, pady=(8, 4))

        self.tree = ttk.Treeview(self, columns=[c[0] for c in COLUMNS], show="headings", height=9,
                                 selectmode="browse")
        for key, head, width in COLUMNS:
            self.tree.heading(key, text=head)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(fill="x", padx=10)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        edit = tk.Frame(self)
        edit.pack(fill="x", padx=10, pady=6)
        self.entries = {}
        for key, label, width in (("issue", "구분", 9), ("company", "회사", 11), ("product", "제품", 24),
                                  ("code", "보험코드", 11)):
            tk.Label(edit, text=label).pack(side="left")
            e = tk.Entry(edit, width=width)
            e.pack(side="left", padx=(2, 8))
            self.entries[key] = e
        for text, cmd in (("수정", self.on_update), ("추가", self.on_add), ("삭제", self.on_delete),
                          ("원본 보기", self.on_image)):
            tk.Button(edit, text=text, command=cmd).pack(side="left", padx=2)

        self.out = scrolledtext.ScrolledText(self, font=("맑은 고딕", 10), wrap="word")
        self.out.pack(fill="both", expand=True, padx=10, pady=4)

        bottom = tk.Frame(self)
        bottom.pack(side="bottom", fill="x", padx=10, pady=(4, 10), before=self.out)  # 창이 작아도 보이게
        tk.Label(bottom, text="담당자").pack(side="left")
        self.who = ttk.Combobox(bottom, state="readonly", width=20)
        self.who.pack(side="left", padx=6)
        tk.Button(bottom, text="안내 문구 복사", command=self.on_copy_message).pack(side="left")
        tk.Button(bottom, text="닫기", width=10, command=self.destroy).pack(side="right")
        tk.Button(bottom, text="전체 요약 복사", command=self.on_copy_all).pack(side="right", padx=6)
        self.btn_reread = tk.Button(bottom, text="다시 읽기", command=lambda: self.start(force=True))
        self.btn_reread.pack(side="right")
        self.start()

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
            if thread.is_alive():
                return self.after(200, poll)
            self.btn_reread.config(state="normal")
            if "error" in result:
                self.status.config(text=f"[오류] {result['error']}")
                return
            self.items, self.linked, self.months = result["ok"]
            self.refresh()

        self.after(200, poll)

    def refresh(self, select=None):
        self.hits = alerts.find(self.items, self.linked)
        self.tree.delete(*self.tree.get_children())
        for i, hit in sorted(enumerate(self.hits), key=lambda x: not x[1].managers):  # 연락할 것부터
            values = [hit.item[k] for k, _, _ in COLUMNS[:-1]]
            values.append(", ".join(alerts.dealers([hit])) or "-")
            self.tree.insert("", "end", iid=str(i), values=values)
        if select is not None and self.tree.exists(str(select)):
            self.tree.selection_set(str(select))
        found = sum(1 for h in self.hits if h.managers)
        self.status.config(text=f"확인 항목 {len(self.hits)}건 중 우리 처방에 있는 것 {found}건  |  "
                                "판독 값은 '원본 보기'로 확인해 주세요.")
        self.out.delete("1.0", "end")
        self.out.insert("1.0", alerts.summary(self.hits, self.months))
        names = alerts.dealers(self.hits)
        self.who.config(values=names)
        self.who.set(names[0] if names else "")

    # --- 판독 값 고치기
    def selected(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def on_select(self, _e=None):
        i = self.selected()
        if i is None:
            return
        for key, entry in self.entries.items():
            entry.delete(0, "end")
            entry.insert(0, self.items[i][key])

    def _typed(self):
        return {key: entry.get().strip() for key, entry in self.entries.items()}

    def _changed(self, select=None):
        alerts.save_items(self.folder, self.items)
        self.refresh(select)

    def on_update(self):
        i = self.selected()
        if i is None or self.linked is None:
            return
        self.items[i] = alerts.clean_item({**self.items[i], **self._typed()})
        self._changed(i)

    def on_add(self):
        new = alerts.clean_item(self._typed())
        if self.linked is None or not (new["product"] or new["company"]):
            return
        self.items.append(new)
        self._changed(len(self.items) - 1)

    def on_delete(self):
        i = self.selected()
        if i is None or self.linked is None:
            return
        del self.items[i]
        self._changed()

    def on_image(self):
        i = self.selected()
        names = [os.path.basename(p) for p in self.paths]
        if i is None or self.items[i]["image"] not in names:
            return messagebox.showinfo("원본 보기", "이미지에서 읽은 항목을 선택해 주세요.", parent=self)
        self.app.open_full(self.paths[names.index(self.items[i]["image"])], names.index(self.items[i]["image"]) + 1)

    # --- 복사
    def _copy(self, text, what):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.config(text=f"복사했습니다: {what}")

    def on_copy_message(self):
        if self.who.get():
            self._copy(alerts.message(self.hits, self.who.get(), self.date), f"{self.who.get()} 안내 문구")

    def on_copy_all(self):
        self._copy(self.out.get("1.0", "end").strip(), "전체 요약")
