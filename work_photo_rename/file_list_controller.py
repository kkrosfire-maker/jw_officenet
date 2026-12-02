"""좌측 파일 목록(ThumbPanel)과 짝을 이루는 파일 추가/삭제/선택 오케스트레이션.

ThumbPanel은 "화면에 어떻게 그릴지"만 알고, "삭제 시 어느 인덱스로 이동할지"
같은 목록 관리 판단은 이 컨트롤러가 맡는다. 실제 이미지 로드·빈 상태 초기화는
앱마다 달라서 on_load(path)/on_empty() 콜백으로 위임한다.
"""
from tkinter import messagebox


def name_key(path):
    """파일 이름순(대소문자 무시, 숫자는 크기순: 2 < 10)."""
    import re
    from pathlib import Path
    parts = re.split(r"(\d+)", Path(path).stem.lower())
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in parts if t != ""], str(path).lower()


class FileListController:
    def __init__(self, thumb_panel, *, on_load, on_empty, nav=None, nav_label=None, status=None,
                 on_removed=None):
        """
        thumb_panel: ThumbPanel 인스턴스
        on_load(path): 활성 파일이 바뀌어 화면에 로드해야 할 때 호출
        on_empty(): 목록이 완전히 비었을 때 호출 (앱이 자기 상태를 초기화)
        nav: ◀▶ 내비게이션 tk.Frame — 파일이 2개 이상일 때만 보인다. None이면 표시 로직 생략.
        nav_label: "n / m" tk.Label. None이면 갱신 생략.
        status(text): 상태표시줄 갱신 콜백 (선택)
        """
        self._panel    = thumb_panel
        self._on_load  = on_load
        self._on_empty = on_empty
        self._nav       = nav
        self._nav_label = nav_label
        self._status     = status
        self._on_removed = on_removed      # on_removed([(원래 위치, 경로), ...]) — 삭제 되돌리기용

        self.files = []
        self.index = 0

    def _set_status(self, text):
        if self._status:
            self._status(text)

    def _update_nav(self):
        if self._nav_label:
            self._nav_label.config(text=f"{self.index + 1} / {len(self.files)}")

    def add_files(self, new_paths: list):
        """중복 경로 제외 후 목록에 추가. 첫 번째 새 파일로 이동."""
        existing = set(self.files)
        to_add   = [p for p in new_paths if p not in existing]
        if not to_add:
            self._set_status("추가할 새 파일이 없습니다. (모두 이미 목록에 있음)")
            return
        self.files.extend(to_add)
        self.files.sort(key=name_key)                    # 어떤 순서로 넣어도 파일 이름순
        self.index = min(self.files.index(p) for p in to_add)   # 새로 넣은 것 중 가장 앞 파일로 이동
        first_new = self.index
        if self._nav and len(self.files) > 1:
            self._nav.pack(side="right", padx=8)
        self._on_load(self.files[first_new])
        self._update_nav()
        self._panel.rebuild(self.files, self.index)

    def insert_after(self, idx: int, path):
        """idx 바로 아래에 path 를 끼워 넣고 그 파일로 이동한다 (이름순 정렬을 하지 않는다)."""
        if not self.files or not (0 <= idx < len(self.files)) or path in self.files:
            return
        self.files.insert(idx + 1, path)
        self.index = idx + 1
        if self._nav and len(self.files) > 1:
            self._nav.pack(side="right", padx=8)
        self._on_load(path)
        self._update_nav()
        self._panel.rebuild(self.files, self.index)
        self._panel.scroll_to(self.index)

    def replace_path(self, old, new):
        """목록의 old 파일을 new 경로로 바꾼다 (보던 위치·스크롤 유지, 다시 불러오지 않음). 고쳐 저장하면서 파일 이름이 바뀔 때 쓴다."""
        if old not in self.files:
            return
        self.files[self.files.index(old)] = new
        self._panel.forget_cache(old)
        y = self._panel.canvas.yview()[0]
        self._panel.rebuild(self.files, self.index)
        self._panel.canvas.update_idletasks()
        self._panel.canvas.yview_moveto(y)

    def select(self, idx: int):
        """썸네일 클릭 또는 ◀▶ 로 파일 이동 — 저장 없이 전환."""
        if not self.files or not (0 <= idx < len(self.files)):
            return
        self.index = idx
        self._update_nav()
        self._panel.highlight(idx)
        self._panel.scroll_to(idx)
        self._on_load(self.files[idx])

    def move(self, src: int, dst: int):
        """src 위치의 파일을 dst 위치로 옮긴다 (드래그 앤 드롭 순서 변경). 보고 있던 파일은 그대로 유지."""
        n = len(self.files)
        if not (0 <= src < n and 0 <= dst < n) or src == dst:
            return
        active = self.files[self.index]
        self.files.insert(dst, self.files.pop(src))
        self.index = self.files.index(active)
        y = self._panel.canvas.yview()[0]
        self._update_nav()
        self._panel.rebuild(self.files, self.index)
        self._panel.canvas.update_idletasks()
        self._panel.canvas.yview_moveto(y)

    def prev(self):
        self.select(self.index - 1)

    def next(self):
        self.select(self.index + 1)

    def remove(self, idx: int):
        if not self.files or not (0 <= idx < len(self.files)):
            return
        active = self.index
        self._panel.forget_cache(self.files[idx])
        gone = self.files.pop(idx)
        if self._on_removed:
            self._on_removed([(idx, gone)])

        if not self.files:
            self.index = 0
            if self._nav:
                self._nav.pack_forget()
            self._panel.rebuild(self.files, self.index)
            self._on_empty()
            return

        # 지금 보고 있던 파일이 아닌 다른 항목을 지운 경우, 미리보기를 바꾸지 않고
        # 인덱스만 목록 축소분만큼 보정한다.
        if idx == active:
            self.index = min(idx, len(self.files) - 1)
            reload_preview = True
        else:
            self.index = active - 1 if idx < active else active
            reload_preview = False

        if self._nav and len(self.files) == 1:
            self._nav.pack_forget()
        if reload_preview:
            self._on_load(self.files[self.index])
        self._update_nav()
        self._panel.remove_item(idx, self.index)   # 전체 재구성 대신 항목 하나만 제거 (버벅임 방지)

    def restore(self, items):
        """삭제했던 항목들을 원래 위치에 되돌린다. items = [(원래 위치, 경로), ...]. 첫 항목으로 이동."""
        items = sorted(items)
        for i, path in items:
            if path not in self.files:
                self.files.insert(min(i, len(self.files)), path)
        if not self.files:
            return
        first = self.files.index(items[0][1])
        self.index = first
        if self._nav and len(self.files) > 1:
            self._nav.pack(side="right", padx=8)
        self._on_load(self.files[first])
        self._update_nav()
        self._panel.rebuild(self.files, self.index)

    def remove_paths(self, paths):
        """경로로 지정한 항목들을 확인 없이 목록에서 뺀다 (다시 실행용). 뺀 (위치, 경로) 목록을 돌려준다."""
        gone = [(i, f) for i, f in enumerate(self.files) if f in set(paths)]
        for i, f in reversed(gone):
            self.remove(i)
        return gone

    def remove_current(self):
        if self.files and 0 <= self.index < len(self.files):
            self.remove(self.index)

    def remove_selected(self):
        """썸네일 체크박스가 선택된(체크된) 항목들을 확인 후 한번에 삭제.

        remove()를 개수만큼 반복 호출하면, 지워지는 항목이 마침 현재 활성 파일이었을
        때마다 미리보기가 매번 다음 파일로 다시 로드된다 — 로드는 자동 코너 감지·
        원근 변환까지 동반해 장당 수백ms가 걸리므로(4000만 화소급 사진 기준 약 0.4초),
        "전체선택 후 일괄삭제" 시 지워질 파일을 연달아 로드했다가 곧바로 버리는 낭비가
        누적되어 창이 몇 초간 멈춘 것처럼 보인다. 그래서 목록은 한 번에 갱신하고,
        미리보기 재로드는 활성 파일 자체가 삭제된 경우 최대 1회만 수행한다.
        """
        idxs = self._panel.checked_indices()
        if not idxs:
            messagebox.showinfo("알림", "선택된 파일이 없습니다.\n썸네일 체크박스를 확인해 주세요.")
            return
        if not messagebox.askyesno(
                "선택 삭제",
                f"체크된 {len(idxs)}개 파일을 목록에서 삭제할까요?\n"
                f"(실제 파일은 삭제되지 않고, 목록에서만 제외됩니다)"):
            return

        idx_set = set(idxs)
        if self._on_removed:
            self._on_removed([(i, self.files[i]) for i in sorted(idx_set)])
        active_path = self.files[self.index] if self.files else None
        for i in idxs:
            self._panel.forget_cache(self.files[i])
        self.files = [f for i, f in enumerate(self.files) if i not in idx_set]

        if not self.files:
            self.index = 0
            if self._nav:
                self._nav.pack_forget()
            self._panel.rebuild(self.files, self.index)
            self._on_empty()
            return

        if active_path in self.files:
            self.index = self.files.index(active_path)
        else:
            self.index = min(self.index, len(self.files) - 1)
            self._on_load(self.files[self.index])

        if self._nav:
            if len(self.files) > 1:
                self._nav.pack(side="right", padx=8)
            else:
                self._nav.pack_forget()
        self._update_nav()
        self._panel.rebuild(self.files, self.index)
