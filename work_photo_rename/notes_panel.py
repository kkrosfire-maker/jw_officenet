"""우측 '특이사항' 패널: 선택한 병원의 제약사별 메모를 보여주고 바로 고칠 수 있다.

- 제약사마다 이름 + 메모 입력칸. 칸 밖을 누르거나 Ctrl+Enter를 누르면 저장(on_edit 호출).
- 이전 달 기록을 이월해서 보여줄 땐 이름 옆에 '9월 기록'처럼 출처를 작게 표시한다.
- 지금 입력 중인 제약사는 강조하고 맨 위로 스크롤한다.
- 제약사마다 '통계없음' 체크칸 (on_nostats). 작업 엑셀에서 이미 처리한 제약사는 이름 앞에 ✓, 일부만 끝났으면 '1/2'.
- 이력에 없는 신규 제약사는 맨 위에 '신규' 칸(set_pending)으로 보여준다. 저장 전 글자는 on_draft 로만 넘긴다.
"""
import tkinter as tk

from ledger import DONE, FINISHED, NOSETTLE, NOSTATS
from names import norm

PANEL_W = 265
BG, ROW_BG, ROW_ON = "#33363a", "#43474c", "#2f6aa8"      # 어두운 화면 속에서도 구분되게 밝은 회색
TEXT_BG = "#565b61"


class NotesPanel:
    def __init__(self, parent, *, on_edit, on_delete=None, on_draft=None, on_nostats=None, width=PANEL_W):
        self._on_edit = on_edit
        self._on_draft = on_draft
        self._on_delete = on_delete
        self._on_nostats = on_nostats
        self._status = {}                   # {norm(제약사): [상태, ...]} 작업 엑셀의 처방월 상태
        self._hospital = ""
        self._done = set()                  # 작업이 끝난(체크된) 제약사 이름(정규화) — 이름 앞에 ✓
        self._rows = []                     # {norm, frame, text, original, pharma}

        self.panel = tk.Frame(parent, bg=BG, width=width)
        self.panel.pack_propagate(False)
        self.mgr = tk.Label(self.panel, text="", bg=BG, fg="#7fc4ff", font=("Malgun Gothic", 10, "bold"),
                            anchor="w", padx=6, pady=3)
        self.mgr.pack(fill="x")
        self.hdr = tk.Label(self.panel, text="특이사항", bg=BG, fg="#e6e6e6", font=("Segoe UI", 9, "bold"),
                            anchor="w", padx=6, pady=4)
        self.hdr.pack(fill="x")
        tk.Label(self.panel, text="병원을 고르면 제약사별 메모가 나옵니다.\n칸 밖을 누르면 저장됩니다.",
                 bg=BG, fg="#a8adb3", font=("Segoe UI", 8), justify="left", anchor="w", padx=6).pack(fill="x")
        inner = tk.Frame(self.panel, bg=BG)
        inner.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(inner, bg=BG, highlightthickness=0, bd=0)
        scr = tk.Scrollbar(inner, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scr.set)
        scr.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.list_frame = tk.Frame(self.canvas, bg=BG)
        self._win = self.canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.list_frame.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        for w in (self.canvas, self.list_frame, self.hdr):
            w.bind("<MouseWheel>", self._on_wheel)

    def _on_wheel(self, e):
        self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def has_focus(self):
        f = self.panel.focus_get()
        return isinstance(f, tk.Text) and str(f).startswith(str(self.panel))

    @property
    def hospital(self):
        """지금 보여 주고 있는 병원."""
        return self._hospital

    # ── 내용 ────────────────────────────────────────────────────────────

    def set_data(self, hospital, entries, current_pharma="", manager=""):
        """entries: [{pharma, note, tag}]. 입력 중인 칸이 있으면 덮어쓰지 않는다. manager: 맨 위에 보일 담당자."""
        if self.has_focus():
            return
        self.mgr.config(text=f"담당자: {manager}" if manager else ("담당자: 미확인" if hospital else ""))
        self.commit_pending()
        keep = self.canvas.yview()[0] if hospital == self._hospital else None    # 같은 병원을 다시 그릴 땐 보던 위치 유지
        self._hospital = hospital
        for w in self.list_frame.winfo_children():
            w.destroy()
        self._rows = []
        self.hdr.config(text=f"특이사항 — {hospital}" if hospital else "특이사항")
        for g in entries:
            self._add_row(g)
        self.highlight(current_pharma)
        if keep is None:
            self.canvas.yview_moveto(0)
        else:
            self.list_frame.update_idletasks()
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            self.canvas.yview_moveto(keep)

    def set_pending(self, hospital, pharma, text=""):
        """신규 제약사 칸을 맨 위에 둔다 (pharma 가 비면 없앤다). 다른 칸은 건드리지 않는다.
        지금 그 병원을 보여 주고 있지 않으면 아무것도 하지 않는다."""
        if hospital != self._hospital:
            return
        old = next((r for r in self._rows if r["pending"]), None)
        if old is not None:
            if pharma and old["pharma"] == pharma:
                return
            self._commit(old)
            self._rows.remove(old)
            old["frame"].destroy()
        if not pharma:
            return
        self._add_row({"pharma": pharma, "note": text, "tag": "신규"}, pending=True)
        self.canvas.yview_moveto(0)

    def commit_pending(self):
        """신규 칸에 적던 글을 넘긴다 (칸을 없애거나 저장하기 직전)."""
        for r in self._rows:
            if r["pending"]:
                self._commit(r)

    def _add_row(self, g, pending=False):
        fr = tk.Frame(self.list_frame, bg=ROW_BG, padx=4, pady=3)
        top_of = self.list_frame.pack_slaves()
        where = {"before": top_of[0]} if pending and top_of else {}
        fr.pack(fill="x", padx=2, pady=2, **where)
        top = tk.Frame(fr, bg=ROW_BG)
        top.pack(fill="x")
        close = tk.Label(top, text="✕", bg=ROW_BG, fg="#b8bdc3", font=("Segoe UI", 9, "bold"), cursor="hand2",
                         padx=4)
        if not pending:                     # 신규 칸은 아직 목록에 없는 제약사라 지울 것이 없다
            close.pack(side="right")
        var = tk.BooleanVar(value=False)
        nostats = tk.Checkbutton(top, text="통계없음", variable=var, bg=ROW_BG, fg="#d6d9dc", selectcolor=TEXT_BG,
                                 activebackground=ROW_BG, activeforeground="white", disabledforeground="#80858b",
                                 font=("Malgun Gothic", 8), bd=0, highlightthickness=0, padx=0, pady=0, cursor="hand2")
        if not pending and self._on_nostats:
            nostats.pack(side="right")
        name = tk.Label(top, text=self._title(g["pharma"]), bg=ROW_BG, fg="#f2f2f2", font=("Malgun Gothic", 9, "bold"),
                        anchor="w")
        name.pack(side="left")
        tag = tk.Label(top, text=f"  {g['tag']}" if g.get("tag") else "", bg=ROW_BG, fg="#d9a441",
                       font=("Malgun Gothic", 8), anchor="w")
        tag.pack(side="left")
        txt = tk.Text(fr, height=1, wrap="word", bg=TEXT_BG, fg="white", insertbackground="white",
                      relief="flat", font=("Malgun Gothic", 9), padx=4, pady=2, undo=True)
        txt.pack(fill="x", pady=(2, 0))
        txt.insert("1.0", g.get("note", ""))
        txt.bind("<KeyRelease>", lambda e, t=txt: self._fit(t), add="+")        # 내용만큼만 줄을 늘린다
        txt.bind("<Configure>", lambda e, t=txt: self._fit(t), add="+")         # 폭이 바뀌면 줄바꿈도 다시 계산
        row = {"norm": norm(g["pharma"]), "frame": fr, "text": txt, "original": g.get("note", ""),
               "pharma": g["pharma"], "labels": (top, name, tag, close), "pending": pending, "var": var, "check": nostats}
        nostats.config(command=lambda r=row: self._on_nostats(self._hospital, r["pharma"], r["var"].get()))
        self._rows.insert(0, row) if pending else self._rows.append(row)
        close.bind("<Button-1>", lambda e, r=row: self._delete(r))
        close.bind("<Enter>", lambda e, c=close: c.config(fg="#ff6b6b"))
        close.bind("<Leave>", lambda e, c=close: c.config(fg="#b8bdc3"))
        txt.bind("<FocusOut>", lambda e, r=row: self._commit(r))
        txt.bind("<Control-Return>", lambda e, r=row: (self._commit(r), "break")[1])
        self._show_state(row)
        for w in (fr, top, name, tag, close, nostats):
            w.bind("<MouseWheel>", self._on_wheel)
        # 메모 칸은 높이를 내용에 맞추므로 안쪽 스크롤이 필요 없다 — 휠은 패널 스크롤로 넘긴다
        # (기본 동작은 칸 자체만 움직이려 해서, 칸이 패널을 덮으면 휠이 먹통처럼 보였다)
        txt.bind("<MouseWheel>", lambda e: (self._on_wheel(e), "break")[1])

    def _title(self, pharma):
        states = self._status.get(norm(pharma), [])
        finished = [s for s in states if s in FINISHED]
        if states and len(finished) == len(states):
            extra = "·".join(dict.fromkeys(s for s in finished if s not in (DONE, NOSTATS)))     # 통계없음은 체크칸이 보여 준다
            return f"✓ {pharma}" + (f" ({extra})" if extra else "")
        if finished:
            return f"{len(finished)}/{len(states)} {pharma}"
        return ("✓ " if norm(pharma) in self._done else "") + pharma

    def _show_state(self, row):
        """이름 앞 표시와 통계없음 체크칸을 현재 상태에 맞춘다."""
        row["labels"][1].config(text=self._title(row["pharma"]))
        states = self._status.get(row["norm"], [])
        on = NOSTATS in states
        row["var"].set(on)
        closed = bool(states) and all(s in (DONE, NOSETTLE) for s in states)        # 이미 입력이 끝난 건은 바꿀 것이 없다
        row["check"].config(state="disabled" if closed and not on else "normal")

    def set_status(self, status):
        """작업 엑셀의 {norm(제약사): [상태, ...]} 를 받아 표시를 갱신한다."""
        self._status = dict(status)
        for r in self._rows:
            self._show_state(r)

    def set_done(self, norms):
        """체크된(작업 끝낸) 제약사 이름 집합을 받아 각 칸 이름 앞에 ✓ 를 붙이거나 뗀다."""
        self._done = set(norms)
        for r in self._rows:
            r["labels"][1].config(text=self._title(r["pharma"]))

    @staticmethod
    def _fit(txt):
        """내용이 없으면 한 줄, 있으면 (줄바꿈 포함) 그 내용이 차지하는 줄 수만큼만 높이를 맞춘다."""
        try:
            n = txt.count("1.0", "end-1c", "update", "displaylines")      # update: 줄바꿈 계산을 먼저 끝낸 뒤 센다
            n = n[0] if isinstance(n, (tuple, list)) else n
            lines = int(n or 0) + 1                      # count 는 두 위치 사이에서 넘어간 줄 수라 실제 줄 수보다 1 작다
            if int(txt.cget("height")) != lines:
                txt.config(height=lines)
                txt.after_idle(lambda: NotesPanel._fit(txt))      # 높이가 바뀌면 줄바꿈이 달라질 수 있어 한 번 더
        except tk.TclError:
            pass

    def _delete(self, row):
        """✕ 를 누르면 호출자에게 물어보고(on_delete가 True를 돌려주면) 이 칸을 바로 없앤다."""
        if self._on_delete and not self._on_delete(self._hospital, row["pharma"]):
            return
        row["frame"].destroy()
        if row in self._rows:
            self._rows.remove(row)

    def flush(self):
        """아직 저장 안 된 입력이 있으면 모두 저장 (창 닫기·저장 직전 호출)."""
        for r in list(self._rows):
            self._commit(r)

    def _commit(self, row):
        text = row["text"].get("1.0", "end").strip()
        if text == row["original"].strip():
            return
        row["original"] = text
        if row["pending"]:                                  # 아직 저장 전: 메모 파일·엑셀에 쓰지 않는다
            if self._on_draft:
                self._on_draft(self._hospital, row["pharma"], text)
            return
        row["labels"][2].config(text="")                    # 직접 고친 메모는 이월 표시 제거
        self._on_edit(self._hospital, row["pharma"], text)

    def note_of(self, hospital, pharma):
        """지금 패널에 보이는 그 병원·제약사의 메모 글자. 그 병원을 보여 주고 있지 않거나 칸이 없으면 None."""
        if hospital != self._hospital:
            return None
        k = norm(pharma)
        for r in self._rows:
            if r["norm"] == k:
                return r["text"].get("1.0", "end").strip()
        return None

    def highlight(self, pharma):
        """지금 입력 중인 제약사 칸을 강조하고 보이는 위치로 스크롤."""
        k = norm(pharma)
        target = None
        for r in self._rows:
            on = bool(k) and r["norm"] == k
            bg = ROW_ON if on else ROW_BG
            r["frame"].config(bg=bg)
            for w in r["labels"]:
                w.config(bg=bg)
            r["check"].config(bg=bg, activebackground=bg)
            if on:
                target = r
        if target is not None:
            self.list_frame.update_idletasks()
            total = max(1, self.list_frame.winfo_reqheight())
            self.canvas.yview_moveto(max(0.0, (target["frame"].winfo_y() - 4) / total))
