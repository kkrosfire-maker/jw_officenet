"""사진 원근 보정 프로그램."""
import ctypes
import os
import sys
import io
import math
import tkinter as tk
from tkinter import filedialog, messagebox
from tkinterdnd2 import TkinterDnD, DND_FILES
import cv2
import numpy as np
from PIL import Image, ImageTk
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from converter import process_image
from corner_memory import CornerMemory
from imageio_utils import read_image, write_image, unique_path
from thumb_panel import ThumbPanel
from file_list_controller import FileListController
from undo_stack import HistoryController
from view_transform import ViewTransform, layout_zoomable, pan_for_anchor
from photo_edits import PhotoEdits
from corner_resolver import resolve_corners, render_resolved, SAVED, LEARNED, FALLBACK
import send_to_labeler
from workbench import IMAGE_EXT, IMAGE_FILETYPES, images_in_folder, read_clipboard

SUPPORTED_EXT      = IMAGE_EXT
SAVE_FOLDER        = "변환파일"
POINT_COLORS       = ["#FF5555", "#55DD55", "#5599FF", "#FFEE44"]
DEBOUNCE_MS        = 60
DOUBLE_CLICK_MS    = 400
ZOOM_MIN, ZOOM_MAX = 0.3, 15.0
GRID_STEP          = 40          # 눈금선 간격 (화면 px)
GRID_COLOR         = "#FF3B3B"


# ── 드래그 가능한 이미지 캔버스 ──────────────────────────────────────────

def _log_error(where: str, exc: BaseException):
    """예외를 APPDATA 아래 photo_converter/error.log 에 남긴다 (pythonw/exe에는 콘솔이 없음)."""
    try:
        import os, time, traceback
        d = Path(os.environ.get("APPDATA") or Path.home()) / "photo_converter"
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "error.log", "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {where}\n")
            f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) + "\n")
    except Exception:
        pass


class ImageCanvas(tk.Canvas):
    """
    이미지 표시 + 꼭짓점 드래그 + 창 리사이즈 대응 + 휠 줌 & 중간버튼 패닝.
    - 창 크기 변경 시 이미지 자동 재렌더링 (50ms 디바운스)
    - 스크롤 휠: 마우스 위치 기준 줌인/아웃
    - 중간 버튼 드래그: 패닝
    - 더블클릭: 줌·패닝 초기화
    """

    def __init__(self, parent, label: str, on_change=None, pannable=True,
                 on_edit_start=None, on_edit_cancel=None, **kw):
        super().__init__(parent, bg="#1a1a1a", highlightthickness=1,
                         highlightbackground="#3a3a3a", **kw)
        self._label     = label
        self._on_change = on_change
        self._on_edit_start  = on_edit_start    # 점 조작 시작 직전 점 목록 전달 (실행취소용)
        self._on_edit_cancel = on_edit_cancel   # 더블클릭으로 조작이 취소됐을 때
        self._pannable  = pannable

        self._cv_img     = None
        self._tk_img     = None
        self._hint_text  = None

        self._view       = ViewTransform()

        self._zoom       = 1.0
        self._pan_x      = 0.0
        self._pan_y      = 0.0
        self._pan_anchor = None

        self._pts: list[list[float]] = []
        self._drag_idx = None
        self._free_drag = False
        self._resize_job = None
        self._grid_on = False

        self._pts_before_click = None   # 더블클릭(뷰 초기화) 판별용 스냅샷
        self._last_click_time  = 0

        self.bind("<Configure>",       self._on_configure)
        self.bind("<Button-1>",        self._drag_start)
        self.bind("<B1-Motion>",       self._drag_motion)
        self.bind("<ButtonRelease-1>", self._drag_end)
        self.bind("<Button-3>",        self._drag_start_free)
        self.bind("<B3-Motion>",       self._drag_motion)
        self.bind("<ButtonRelease-3>", self._drag_end)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<Motion>",          self._hover)
        if self._pannable:
            self.bind("<MouseWheel>",      self._on_scroll)
            self.bind("<Button-2>",        self._pan_start)
            self.bind("<B2-Motion>",       self._pan_motion)

        self._draw_label()

    # ── 공개 API ────────────────────────────────────────────────────────

    def show(self, cv_img, pts=None, reset_view=False):
        self._cv_img    = cv_img
        self._hint_text = None
        if pts is not None:
            self._pts = [list(p) for p in pts]
        if reset_view:
            self._zoom, self._pan_x, self._pan_y = 1.0, 0.0, 0.0
        self._render()

    def set_points(self, pts):
        self._pts = [list(p) for p in pts]
        self._redraw()

    def get_points(self):
        return self._pts

    def points_to_view_corners(self):
        """네 꼭짓점을 캔버스 화면의 네 모서리 끝으로 보낸다 (사진 밖 포함). 성공 여부 반환."""
        if self._cv_img is None or self._view.scale <= 0:
            return False
        cw, ch = self.winfo_width(), self.winfo_height()
        self.set_points([self._view.to_image(x, y)
                         for x, y in ((0, 0), (cw - 1, 0), (cw - 1, ch - 1), (0, ch - 1))])
        return True

    def set_grid(self, on: bool):
        self._grid_on = bool(on)
        self._redraw()

    def show_hint(self, text="이미지를 여기에 드래그 & 드롭"):
        self._cv_img    = None
        self._tk_img    = None
        self._hint_text = text
        self._pts       = []
        self._render()

    def clear(self):
        self._cv_img = self._tk_img = self._hint_text = None
        self._pts = []
        self.delete("all")
        self._draw_label()

    def reset_view(self, event=None):
        """줌/패닝만 초기 상태로 되돌린다 (꼭짓점 위치는 건드리지 않음)."""
        self._zoom, self._pan_x, self._pan_y = 1.0, 0.0, 0.0
        self._render()

    def _on_double_click(self, event):
        # 더블클릭의 두 번의 클릭 각각이 _drag_start를 거치며 근처 꼭짓점을
        # 클릭 위치로 스냅시킬 수 있으므로, 더블클릭 직전 상태로 점 위치도 복원한다.
        if self._pts_before_click is not None and self._pts_before_click != self._pts:
            self._pts = [list(p) for p in self._pts_before_click]
            if self._on_edit_cancel:
                self._on_edit_cancel()
            if self._on_change:
                self._on_change(self._pts)
        self.reset_view()

    # ── 렌더링 ──────────────────────────────────────────────────────────

    def _render(self):
        self.update_idletasks()
        cw = max(self.winfo_width(),  200)
        ch = max(self.winfo_height(), 200)

        self.delete("all")

        if self._hint_text or self._cv_img is None:
            if self._hint_text:
                self.create_text(cw // 2, ch // 2,
                                 text=self._hint_text,
                                 fill="#444", font=("Segoe UI", 14))
            self._draw_label()
            return

        h, w = self._cv_img.shape[:2]
        lay  = layout_zoomable(w, h, cw, ch, self._zoom, self._pan_x, self._pan_y)
        nw, nh = lay.width, lay.height
        self._view.apply(lay)

        resized = cv2.resize(self._cv_img, (nw, nh), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        self._tk_img = ImageTk.PhotoImage(Image.fromarray(rgb))

        self._draw_label()
        self.create_image(self._view.ox, self._view.oy, anchor="nw", image=self._tk_img)
        self._draw_grid()
        if len(self._pts) == 4:
            self._draw_overlay()

    def _redraw(self):
        self.delete("all")
        self._draw_label()
        if self._tk_img is not None:
            self.create_image(self._view.ox, self._view.oy, anchor="nw", image=self._tk_img)
            self._draw_grid()
        if len(self._pts) == 4 and self._view.scale > 0:
            self._draw_overlay()

    def _draw_grid(self):
        """사진 위에 가로세로 눈금선 (화면 기준 일정 간격, 사진 영역 안에만)."""
        if not self._grid_on or self._tk_img is None:
            return
        x0, y0 = self._view.ox, self._view.oy
        x1, y1 = x0 + self._tk_img.width(), y0 + self._tk_img.height()
        # 캔버스 밖으로 나간 부분은 그리지 않음 (줌·패닝 시)
        cw, ch = self.winfo_width(), self.winfo_height()
        vx0, vy0 = max(x0, 0), max(y0, 0)
        vx1, vy1 = min(x1, cw), min(y1, ch)
        if vx1 <= vx0 or vy1 <= vy0:
            return
        step = GRID_STEP
        x = x0 + math.ceil((vx0 - x0) / step) * step
        while x <= vx1:
            self.create_line(x, vy0, x, vy1, fill=GRID_COLOR, dash=(3, 3))
            x += step
        y = y0 + math.ceil((vy0 - y0) / step) * step
        while y <= vy1:
            self.create_line(vx0, y, vx1, y, fill=GRID_COLOR, dash=(3, 3))
            y += step

    def _draw_label(self):
        self.create_text(10, 10, anchor="nw", text=self._label,
                         fill="#555", font=("Segoe UI", 9))

    def _canvas_pts(self):
        return [self._view.to_canvas(px, py) for px, py in self._pts]

    def _draw_overlay(self):
        cpts = self._canvas_pts()
        flat = [v for p in cpts for v in p]
        self.create_polygon(*flat, outline="#00DDDD", fill="", width=2, dash=(8, 4))
        for i, (cx, cy) in enumerate(cpts):
            r = 11 if i == self._drag_idx else 9
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             fill=POINT_COLORS[i], outline="white",
                             width=3 if i == self._drag_idx else 2)
            self.create_text(cx, cy, text=str(i + 1),
                             fill="black", font=("Arial", 8, "bold"))

    # ── 리사이즈 ────────────────────────────────────────────────────────

    def _on_configure(self, event):
        if self._cv_img is None and not self._hint_text:
            return
        if self._resize_job:
            self.after_cancel(self._resize_job)
        self._resize_job = self.after(50, self._render)

    # ── 드래그 ──────────────────────────────────────────────────────────

    def _img_coord(self, cx, cy, clamp=True):
        if self._cv_img is None:
            return None
        if not clamp:
            # 우클릭 드래그: 사진 밖(검은 영역)으로도 점을 보낼 수 있다
            return self._view.to_image(cx, cy) if self._view.scale > 0 else None
        h, w = self._cv_img.shape[:2]
        return self._view.to_image_clamped(cx, cy, w, h)

    def _closest_idx(self, cx, cy):
        """캔버스 어디를 클릭하든 4개 꼭짓점 중 가장 가까운 것의 인덱스."""
        pts = self._canvas_pts()
        if not pts:
            return None
        return min(range(len(pts)), key=lambda i: (cx - pts[i][0]) ** 2 + (cy - pts[i][1]) ** 2)

    def _drag_start_free(self, event):
        """우클릭 드래그: 왼쪽 버튼과 같지만 사진 밖으로도 나갈 수 있다."""
        self._free_drag = True
        self._drag_start(event)

    def _drag_start(self, event):
        # 더블클릭(뷰 초기화) 판별: 직전 클릭과 짧은 시간 안이면 같은 제스처로 보고
        # 스냅샷을 유지, 아니면 새 클릭 시퀀스로 보고 지금 상태를 스냅샷한다.
        if event.time - self._last_click_time > DOUBLE_CLICK_MS:
            self._pts_before_click = [list(p) for p in self._pts]
            if self._on_edit_start and len(self._pts) == 4:
                self._on_edit_start(self._pts_before_click)
        self._last_click_time = event.time

        idx = None
        if len(self._pts) == 4:
            # 어디를 클릭해도 가장 가까운 꼭짓점을 클릭 위치로 즉시 이동
            idx = self._closest_idx(event.x, event.y)
            coord = self._img_coord(event.x, event.y, clamp=not self._free_drag)
            if coord:
                self._pts[idx] = list(coord)
                self._redraw()
                if self._on_change:
                    self._on_change(self._pts)
        self._drag_idx = idx

        if idx is None and self._pannable:
            # 꼭짓점이 4개가 아니면(=조정 대상 없음) 왼쪽 버튼 드래그로 화면을 이동(패닝)
            self._pan_anchor = (event.x - self._pan_x, event.y - self._pan_y)

    def _drag_motion(self, event):
        if self._drag_idx is not None and self._pts:
            coord = self._img_coord(event.x, event.y, clamp=not self._free_drag)
            if coord:
                self._pts[self._drag_idx] = list(coord)
                self._redraw()
                if self._on_change:
                    self._on_change(self._pts)
            return
        if self._pan_anchor is not None:
            self._pan_x = event.x - self._pan_anchor[0]
            self._pan_y = event.y - self._pan_anchor[1]
            self._render()

    def _drag_end(self, event):
        self._free_drag  = False
        self._drag_idx   = None
        self._pan_anchor = None
        self._redraw()

    def _hover(self, event):
        if len(self._pts) == 4:
            self.configure(cursor="fleur")
        elif self._cv_img is not None:
            self.configure(cursor="hand2")
        else:
            self.configure(cursor="")

    # ── 줌 & 패닝 ───────────────────────────────────────────────────────

    def _on_scroll(self, event):
        if self._cv_img is None:
            return
        old = self._img_coord(event.x, event.y)
        if old is None:
            return
        ix, iy = old

        factor     = 1.2 if event.delta > 0 else 1 / 1.2
        self._zoom = max(ZOOM_MIN, min(ZOOM_MAX, self._zoom * factor))

        self.update_idletasks()
        h, w = self._cv_img.shape[:2]
        lay  = layout_zoomable(w, h, self.winfo_width(), self.winfo_height(), self._zoom)
        self._pan_x, self._pan_y = pan_for_anchor(lay, event.x, event.y, ix, iy)

        self._render()

    def _pan_start(self, event):
        self._pan_anchor = (event.x - self._pan_x, event.y - self._pan_y)

    def _pan_motion(self, event):
        if self._pan_anchor is None:
            return
        self._pan_x = event.x - self._pan_anchor[0]
        self._pan_y = event.y - self._pan_anchor[1]
        self._render()


# ── 메인 앱 ─────────────────────────────────────────────────────────────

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


def _apply_window_icon(win):
    """소스 실행·exe 실행 모두에서 app.ico를 창 아이콘으로 적용한다."""
    here = Path(__file__).resolve().parent
    for root in (Path(getattr(sys, "_MEIPASS", here)), here, here.parent):
        ico = root / "app.ico"
        if ico.exists():
            try:
                win.iconbitmap(default=str(ico))
                _crisp_taskbar_icon(win, ico)
            except Exception:
                pass
            return


class App(TkinterDnD.Tk):
    def __init__(self):
        super().__init__()
        self.title("사진 원근 보정")
        _apply_window_icon(self)
        self.geometry("1360x750")
        self.configure(bg="#242424")
        self.resizable(True, True)

        self._cv_orig       = None
        self._cv_result     = None
        self._current_path  = None
        self._transform_job = None
        self._memory        = CornerMemory()
        self._edits         = PhotoEdits()   # 사진별 회전·꼭짓점 조정 기억
        self.report_callback_exception = lambda t, v, tb: _log_error("tk callback", v)

        # 꼭짓점 위치 실행취소(Ctrl+Z) / 다시실행(Ctrl+Y). 스냅샷 = 꼭짓점 좌표 목록
        self._history = HistoryController(
            snapshot_fn=lambda: [list(p) for p in self._orig_cv.get_points()],
            restore_fn=self._restore_points,
        )

        self._build_ui()

        self._files = FileListController(
            self._thumb_panel,
            on_load=self._load,
            on_empty=self._on_files_empty,
            nav=self._nav,
            nav_label=self._nav_lbl,
            status=lambda t: self._st.config(text=t),
        )

        self._setup_dnd()
        self.bind("<Delete>", self._on_key_delete)
        self.bind_all("<Control-c>", self._on_key_copy)
        self.bind_all("<Control-C>", self._on_key_copy)
        self.bind_all("<Control-v>", self._on_key_paste)
        self.bind_all("<Control-V>", self._on_key_paste)
        self._history.bind_keys(self, ignore_types=(tk.Entry, tk.Text),
                                status_fn=self._history_status)
        self.after(120, self._show_hint)

    # ── UI ──────────────────────────────────────────────────────────────

    def _build_ui(self):
        tb = tk.Frame(self, bg="#2e2e2e", pady=6)
        tb.pack(fill="x")

        B = dict(bg="#3d4043", fg="white", relief="flat",
                 padx=11, pady=4, cursor="hand2",
                 font=("Segoe UI", 9), bd=0,
                 activebackground="#4e5255", activeforeground="white")

        tk.Button(tb, text="파일 열기",  command=self._open_file,   **B).pack(side="left", padx=4)
        tk.Button(tb, text="폴더 열기",  command=self._open_folder, **B).pack(side="left", padx=4)
        _sep(tb)
        tk.Button(tb, text="전체 영역", command=self._corners_to_edges, **B).pack(side="left", padx=4)
        tk.Button(tb, text="학습적용",  command=self._redetect,    **B).pack(side="left", padx=4)
        tk.Button(tb, text="학습하기",   command=self._learn,       **B).pack(side="left", padx=4)
        self._learn_lbl = tk.Label(tb, text="", bg="#2e2e2e", fg="#aaa", font=("Segoe UI", 9),
                                   cursor="hand2")
        self._learn_lbl.pack(side="left", padx=(2, 4))
        self._learn_lbl.bind("<Button-3>", self._learn_menu)
        _sep(tb)
        tk.Button(tb, text="다음단계로 전송",      command=self._send_to_labeler,  **B).pack(side="left", padx=4)
        tk.Button(tb, text="변환파일 저장",       command=self._save,             **B).pack(side="left", padx=4)
        tk.Button(tb, text="변환파일 전체 저장",   command=self._save_all,         **B).pack(side="left", padx=4)
        tk.Button(tb, text="클립보드 복사",        command=self._copy_to_clipboard,**B).pack(side="left", padx=4)
        tk.Button(tb, text="변환파일 폴더 열기",   command=self._open_output_folder,**B).pack(side="left", padx=4)
        _sep(tb)
        tk.Button(tb, text="↶ 되돌리기", command=lambda: self._history_status("undo", self._history.undo()),
                  **B).pack(side="left", padx=4)
        _sep(tb)
        tk.Button(tb, text="↺ 좌회전", command=self._rotate_left,  **B).pack(side="left", padx=4)
        tk.Button(tb, text="↻ 우회전", command=self._rotate_right, **B).pack(side="left", padx=4)
        _sep(tb)
        tk.Button(tb, text="원래대로", command=self._reset_views, **B).pack(side="left", padx=4)
        _sep(tb)
        self._grid_var = tk.BooleanVar(value=False)
        tk.Checkbutton(tb, text="눈금선", variable=self._grid_var,
                       command=lambda: self._res_cv.set_grid(self._grid_var.get()),
                       bg="#2e2e2e", fg="white", selectcolor="#3d4043",
                       activebackground="#2e2e2e", activeforeground="white",
                       font=("Segoe UI", 9), cursor="hand2").pack(side="left", padx=4)

        # 배치 네비 (폴더·다중 파일 로드 시 표시)
        self._nav = tk.Frame(tb, bg="#2e2e2e")
        tk.Button(self._nav, text="◀", command=lambda: self._files.prev(), **B).pack(side="left", padx=2)
        self._nav_lbl = tk.Label(self._nav, text="", bg="#2e2e2e", fg="#aaa",
                                  font=("Segoe UI", 9), width=10)
        self._nav_lbl.pack(side="left")
        tk.Button(self._nav, text="▶", command=lambda: self._files.next(), **B).pack(side="left", padx=2)
        tk.Button(self._nav, text="전체 자동 처리", command=self._batch, **B).pack(side="left", padx=6)

        # 메인 컨텐츠 영역
        content = tk.Frame(self, bg="#242424")
        content.pack(fill="both", expand=True, padx=6, pady=6)

        # 좌측: 썸네일 패널
        self._thumb_panel = ThumbPanel(
            content,
            on_select=lambda idx: self._files.select(idx),
            on_delete=lambda idx: self._files.remove(idx),
            on_delete_selected=lambda: self._files.remove_selected(),
            extra_menu_items=[("Copy", self._select_and_copy)],
            checkbox_default=True,
            open_label="Open",
            delete_label="Delete",
        )

        # 중앙+우측: 원본 | 결과 캔버스
        pv = tk.Frame(content, bg="#242424")
        pv.pack(side="left", fill="both", expand=True)

        self._orig_cv = ImageCanvas(
            pv,
            "원본  |  클릭·드래그: 가장 가까운 꼭짓점 이동   /   우클릭 드래그: 사진 밖으로 이동",
            on_change=self._on_pts_change,
            pannable=False,
            on_edit_start=self._history.push,
            on_edit_cancel=self._history.discard_last,
        )
        self._orig_cv.pack(side="left", fill="both", expand=True, padx=(0, 3))

        self._res_cv = ImageCanvas(
            pv,
            "결과  |  드래그: 화면 이동   /   휠: 줌   /   더블클릭: 뷰 초기화",
        )
        self._res_cv.pack(side="right", fill="both", expand=True, padx=(3, 0))

        self._st = tk.Label(self, text="파일을 열거나 창에 드래그 & 드롭하세요.",
                             bg="#2e2e2e", fg="#888", anchor="w",
                             font=("Segoe UI", 9), padx=8, pady=4)
        self._st.pack(fill="x", side="bottom")
        self._update_learn_label()

    def _show_hint(self):
        if self._cv_orig is None:
            self._orig_cv.show_hint()
            self._res_cv.show_hint("변환 결과가 여기에 표시됩니다")

    # ── 썸네일 패널 연동 ─────────────────────────────────────────────────

    def _select_and_copy(self, idx: int):
        self._files.select(idx)
        self._copy_to_clipboard()

    def _on_files_empty(self):
        self._cv_orig       = None
        self._cv_result     = None
        self._current_path  = None
        self._orig_cv.show_hint()
        self._res_cv.show_hint("변환 결과가 여기에 표시됩니다")
        self._st.config(text="파일을 열거나 창에 드래그 & 드롭하세요.")

    def _on_key_delete(self, event):
        self._files.remove_current()

    def _on_key_copy(self, event):
        # 입력 위젯(Entry/Text 등)에 포커스가 있으면 기본 텍스트 복사 동작을 방해하지 않는다
        w = event.widget
        if isinstance(w, (tk.Entry, tk.Text)) or w.winfo_class() in ("Entry", "Text", "TEntry"):
            return
        self._copy_to_clipboard()
        return "break"

    def _on_key_paste(self, event):
        w = event.widget
        if isinstance(w, (tk.Entry, tk.Text)) or w.winfo_class() in ("Entry", "Text", "TEntry"):
            return
        self._paste_from_clipboard()
        return "break"

    def _paste_from_clipboard(self):
        """Ctrl+V — 클립보드의 파일(탐색기 복사)이나 이미지(캡처)를 파일 목록에 추가."""
        try:
            clip = read_clipboard()
        except Exception as e:
            _log_error("paste", e)
            self._st.config(text=f"클립보드를 읽을 수 없습니다: {e}")
            return
        if clip.kind == "files":
            self._files.add_files(clip.files)
        elif clip.kind == "no_images":
            self._st.config(text="클립보드의 파일 중 지원하는 이미지가 없습니다.")
        elif clip.kind == "empty":
            self._st.config(text="클립보드에 이미지가 없습니다.")
        else:
            # 캡처 이미지는 파일이 없으므로 임시 폴더에 저장한 뒤 목록에 넣는다
            folder = Path(tempfile.gettempdir()) / "photo_converter_paste"
            folder.mkdir(parents=True, exist_ok=True)
            p = unique_path(folder, "붙여넣기_" + datetime.now().strftime("%y%m%d_%H%M%S"), ".png")
            if write_image(str(p), clip.image):
                self._files.add_files([str(p)])
            else:
                self._st.config(text="클립보드 이미지를 저장하지 못했습니다.")

    # ── DnD ─────────────────────────────────────────────────────────────

    def _setup_dnd(self):
        for w in (self, self._orig_cv, self._res_cv):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", self._on_drop)

    def _on_drop(self, event):
        files = self.tk.splitlist(event.data)
        imgs  = sorted(f for f in files if Path(f).suffix.lower() in SUPPORTED_EXT)
        if not imgs:
            self._st.config(text="지원하지 않는 파일 형식입니다.")
            return
        self._files.add_files(imgs)

    # ── 파일 열기 ────────────────────────────────────────────────────────

    def _open_file(self):
        p = filedialog.askopenfilename(filetypes=IMAGE_FILETYPES)
        if p:
            self._files.add_files([p])

    def _open_folder(self):
        folder = filedialog.askdirectory()
        if not folder:
            return
        files = images_in_folder(folder)
        if not files:
            messagebox.showinfo("알림", "지원하는 이미지가 없습니다.")
            return
        self._files.add_files(files)

    # ── 이미지 로드 & 감지 ───────────────────────────────────────────────

    def _load(self, path: str):
        # 한 장이 실패해도 다른 사진으로 계속 넘어갈 수 있게, 어떤 예외도 여기서 막는다
        try:
            img = read_image(path)
        except Exception as e:
            _log_error("read_image", e)
            self._st.config(text=f"읽기 실패: {Path(path).name} ({e})")
            return
        if img is None:
            self._st.config(text=f"읽기 실패: {path}")
            return
        img = _rotate_quarter(img, self._edits.rotation(path))
        self._cv_orig      = img
        self._cv_result    = None
        self._current_path = path
        self._history.clear()
        self._res_cv.clear()
        self.update_idletasks()
        self._st.config(text=f"{Path(path).name}  ({img.shape[1]}×{img.shape[0]})")
        try:
            self._redetect(silent=True)
        except Exception as e:
            _log_error("redetect", e)
            self._st.config(text=f"자동 감지 중 오류: {e} — 꼭짓점을 직접 맞춰주세요.")

    def _redetect(self, silent=False):
        if self._cv_orig is None:
            return
        if not silent and len(self._orig_cv.get_points()) == 4:
            self._history.push([list(p) for p in self._orig_cv.get_points()])   # 재감지도 되돌릴 수 있게
        saved = self._edits.saved_pts(self._current_path) if silent else None
        res = resolve_corners(self._cv_orig, saved_pts=saved, memory=self._memory,
                              on_error=_log_error)
        self._orig_cv.show(self._cv_orig, res.pts, reset_view=True)
        self._apply()
        if res.source == LEARNED:
            self._st.config(text=f"학습된 영역 적용 (참고: {res.detail or '이전 사진'}). "
                                 "틀리면 꼭짓점을 고친 뒤 '학습하기'를 다시 누르세요.")
        elif silent or res.source == SAVED:
            return
        elif res.source == FALLBACK:
            self._st.config(text="자동 감지 실패 — 꼭짓점을 드래그해 영역을 맞춰주세요.")
        else:
            self._st.config(text="자동 감지 완료. 꼭짓점 드래그로 미세 조정하세요.")

    def _corners_to_edges(self):
        """네 꼭짓점을 화면(캔버스)의 네 모서리 끝으로 보낸다 — 사진 밖 검은 영역 포함."""
        if self._cv_orig is None:
            return
        if len(self._orig_cv.get_points()) == 4:
            self._history.push([list(p) for p in self._orig_cv.get_points()])
        if self._orig_cv.points_to_view_corners():
            self._apply()
            self._st.config(text="꼭짓점을 화면 모서리 끝으로 옮겼습니다. (되돌리기로 복구 가능)")

    # ── 변환 ─────────────────────────────────────────────────────────────

    def _on_pts_change(self, _pts):
        if self._transform_job:
            self.after_cancel(self._transform_job)
        self._transform_job = self.after(DEBOUNCE_MS, self._apply)

    def _apply(self):
        if self._cv_orig is None:
            return
        pts = self._orig_cv.get_points()
        r = process_image(
            self._cv_orig,
            pts=np.array(pts, dtype="float32") if len(pts) == 4 else None,
        )
        self._cv_result = r.image
        self._res_cv.show(r.image)
        if self._current_path:
            self._edits.save_pts(self._current_path, pts)

    # ── 실행취소 ─────────────────────────────────────────────────────────

    def _restore_points(self, pts):
        self._orig_cv.set_points(pts)
        self._apply()

    def _history_status(self, action, ok):
        name = "되돌리기" if action == "undo" else "다시 실행"
        self._st.config(text=name + (" 완료" if ok else " — 더 이상 없습니다."))

    # ── 학습 ─────────────────────────────────────────────────────────────

    def _learn(self):
        if self._cv_orig is None:
            messagebox.showwarning("알림", "학습할 사진이 없습니다.")
            return
        pts = self._orig_cv.get_points()
        if len(pts) != 4:
            return
        source = Path(self._current_path).name if self._current_path else ""
        n = self._memory.add(self._cv_orig, pts, source)
        self._update_learn_label()
        self._st.config(text=f"학습 완료 — 비슷한 사진에는 이 영역이 자동 적용됩니다. (학습된 사진 {n}장)")

    def _update_learn_label(self):
        n = len(self._memory)
        self._learn_lbl.config(text=f"학습 {n}장" if n else "")

    def _learn_menu(self, event):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="학습 기록 모두 지우기", command=self._clear_learning)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _clear_learning(self):
        if not messagebox.askyesno("학습 초기화",
                                   f"학습된 사진 {len(self._memory)}장의 기록을 모두 지울까요?"):
            return
        self._memory.clear()
        self._update_learn_label()
        self._st.config(text="학습 기록을 모두 지웠습니다.")

    # ── 회전 ──────────────────────────────────────────────────────────────

    def _rotate_left(self):
        if self._cv_orig is None:
            return
        self._cv_orig = cv2.rotate(self._cv_orig, cv2.ROTATE_90_COUNTERCLOCKWISE)
        self._turn(-1)

    def _rotate_right(self):
        if self._cv_orig is None:
            return
        self._cv_orig = cv2.rotate(self._cv_orig, cv2.ROTATE_90_CLOCKWISE)
        self._turn(1)

    def _rot_now(self):
        return self._edits.rotation(self._current_path)

    def _turn(self, delta):
        """회전 횟수를 기록하고, 좌표계가 바뀌었으므로 점 기록·저장된 조정은 버리고 재감지."""
        if self._current_path:
            self._edits.turn(self._current_path, delta)
        self._history.clear()
        self._redetect(silent=True)

    # ── 뷰 초기화 ────────────────────────────────────────────────────────

    def _reset_views(self):
        """확대/축소·이동으로 틀어진 화면을 원래 배율로 되돌린다 (꼭짓점은 유지)."""
        self._orig_cv.reset_view()
        self._res_cv.reset_view()

    # ── 클립보드 ─────────────────────────────────────────────────────────

    def _copy_to_clipboard(self):
        if self._cv_result is None:
            messagebox.showwarning("알림", "복사할 결과 이미지가 없습니다.")
            return
        try:
            rgb = cv2.cvtColor(self._cv_result, cv2.COLOR_BGR2RGB)
            buf = io.BytesIO()
            Image.fromarray(rgb).save(buf, "BMP")
            data = buf.getvalue()[14:]   # BMP 파일 헤더 14바이트 제거
            buf.close()

            k32 = ctypes.windll.kernel32
            k32.GlobalAlloc.restype  = ctypes.c_void_p
            k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
            k32.GlobalLock.restype   = ctypes.c_void_p
            k32.GlobalLock.argtypes  = [ctypes.c_void_p]
            k32.GlobalUnlock.argtypes = [ctypes.c_void_p]

            CF_DIB   = 8
            GMEM_MOV = 0x0002
            hMem = k32.GlobalAlloc(GMEM_MOV, len(data))
            ptr  = k32.GlobalLock(hMem)
            ctypes.memmove(ptr, data, len(data))
            k32.GlobalUnlock(hMem)

            u32 = ctypes.windll.user32
            u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            u32.OpenClipboard(0)
            try:
                u32.EmptyClipboard()
                u32.SetClipboardData(CF_DIB, hMem)
            finally:
                u32.CloseClipboard()
            self._st.config(text="클립보드에 복사됨")
        except Exception as e:
            messagebox.showerror("오류", f"클립보드 복사 실패: {e}")

    # ── 저장 ────────────────────────────────────────────────────────────

    def _open_output_folder(self):
        """현재 사진 옆의 '변환파일' 폴더를 탐색기로 연다 (없으면 사진이 있는 폴더)."""
        if not self._current_path:
            messagebox.showinfo("알림", "열린 사진이 없습니다.")
            return
        out_dir = Path(self._current_path).parent / SAVE_FOLDER
        if not out_dir.is_dir():
            messagebox.showinfo("알림", "아직 저장된 변환파일이 없습니다.\n"
                                        "'변환파일 폴더에 저장' 또는 '전체 자동 처리'를 먼저 실행하세요.")
            return
        os.startfile(str(out_dir))

    def _save(self):
        if self._cv_result is None or not self._current_path:
            messagebox.showwarning("알림", "저장할 결과 이미지가 없습니다.")
            return
        p       = Path(self._current_path)
        out_dir = p.parent / SAVE_FOLDER
        out_dir.mkdir(exist_ok=True)
        out = unique_path(out_dir, p.stem, p.suffix)
        if write_image(str(out), self._cv_result):
            self._st.config(text=f"저장됨: {out}")
            os.startfile(str(out_dir))
        else:
            messagebox.showerror("오류", "저장 실패")

    def _save_as(self):
        if self._cv_result is None:
            messagebox.showwarning("알림", "저장할 결과 이미지가 없습니다.")
            return
        p    = Path(self._current_path) if self._current_path else Path("image")
        path = filedialog.asksaveasfilename(
            initialdir=str(p.parent / SAVE_FOLDER),
            initialfile=p.stem,
            defaultextension=p.suffix or ".png",
            filetypes=[("PNG", "*.png"), ("JPEG", "*.jpg"), ("BMP", "*.bmp"),
                       ("모든 파일", "*.*")])
        if not path:
            return
        dest = Path(path)
        if dest.exists() and not messagebox.askyesno(
                "덮어쓰기 확인", f"'{dest.name}' 이(가) 이미 존재합니다.\n덮어쓸까요?"):
            return
        if write_image(path, self._cv_result):
            self._st.config(text=f"저장됨: {path}")
            os.startfile(str(dest.parent))
        else:
            messagebox.showerror("오류", "저장 실패")

    # ── 배치 ────────────────────────────────────────────────────────────

    def _checked_targets(self):
        return [(i, fpath) for i, fpath in enumerate(self._files.files)
                if self._thumb_panel.is_checked(i)]

    def _batch(self):
        self._run_batch("전체 자동 처리", use_edits=False,
                        how="자동 감지(학습된 영역 우선)로 처리하여")

    def _save_all(self):
        self._run_batch("변환파일 전체 저장", use_edits=True,
                        how="사진별로 직접 조정한 꼭짓점·회전 그대로\n(조정 안 한 사진은 자동 감지로)")

    def _send_to_labeler(self):
        self._run_batch("다음단계로 전송",use_edits=True, send=True,
                        how="사진별로 직접 조정한 꼭짓점·회전 그대로\n(조정 안 한 사진은 자동 감지로) 변환해서")

    def _run_batch(self, title, use_edits, how, send=False):
        # 현재 화면의 조정 중인 상태도 반영되도록 저장소를 먼저 갱신
        if use_edits and self._cv_orig is not None:
            self._apply()
        targets = self._checked_targets()
        if not targets:
            messagebox.showinfo("알림", "처리할 파일이 없습니다.\n썸네일 체크박스를 확인해 주세요.")
            return
        if not messagebox.askyesno(title,
                                    f"체크된 {len(targets)}개 파일을 {how}\n"
                                    + ("'변환파일' 폴더에 저장하고 사진문구넣기로 보낼까요?" if send
                                       else "'변환파일' 폴더에 저장할까요?")
                                    + "\n(기존 파일은 덮어쓰지 않습니다)"):
            return
        edits = self._edits.copy() if use_edits else PhotoEdits()

        def worker():
            ok = fail = 0
            saved = []
            for seq, (i, fpath) in enumerate(targets):
                self.after(0, lambda s=seq: self._st.config(
                    text=f"처리 중... {s + 1}/{len(targets)}"))
                img = read_image(fpath)
                if img is None:
                    fail += 1; continue
                img = _rotate_quarter(img, edits.rotation(fpath))
                res = resolve_corners(img, saved_pts=edits.saved_pts(fpath),
                                      memory=self._memory, on_error=_log_error)
                p       = Path(fpath)
                out_dir = p.parent / SAVE_FOLDER
                out_dir.mkdir(exist_ok=True)
                out = unique_path(out_dir, p.stem, p.suffix)
                if write_image(str(out), render_resolved(img, res)):
                    ok += 1
                    saved.append(str(out))
                else:
                    fail += 1

            def done():
                if send and saved:
                    result = send_to_labeler.send(saved)
                    msg = {"sent": "사진문구넣기에 추가했습니다.", "launched": "사진문구넣기를 실행했습니다.",
                           None: "사진문구넣기를 찾지 못했습니다. (변환파일 폴더에는 저장됨)"}[result]
                    if result is None or fail:
                        messagebox.showwarning("다음단계로 전송",f"성공 {ok}개, 실패 {fail}개\n{msg}")
                    else:
                        self._st.config(text=f"{len(saved)}장 저장 후 {msg}")
                    return
                messagebox.showinfo(
                    "완료", f"완료: 성공 {ok}개, 실패 {fail}개\n'변환파일' 폴더에 저장됨")
                if ok:
                    os.startfile(str(Path(targets[0][1]).parent / SAVE_FOLDER))
            self.after(0, done)
            self.after(0, lambda: self._st.config(
                text=f"처리 완료: {ok}/{len(targets)}"))

        threading.Thread(target=worker, daemon=True).start()


def _rotate_quarter(img, k):
    """시계방향 90도 k번 회전 (k=0이면 그대로)."""
    for _ in range(k % 4):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    return img


def _sep(parent):
    tk.Frame(parent, bg="#484848", width=1, height=26).pack(side="left", padx=8)


if __name__ == "__main__":
    App().mainloop()
