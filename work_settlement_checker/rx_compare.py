"""'통계 비교' 탭 — 화면과 work_rx_rawdata_converter(캡처 읽기·비교·담당자)를 잇는다. 해석·비교 규칙은 그쪽에만 있다.

넣은 캡처와 고친 값은 창이 열려 있는 동안만 기억한다. rawdata·담당자 파일 위치는 compare.json 에 남긴다.
원본 파일은 읽기만 한다.
"""
import base64
import json
import os
import sys
import threading
from dataclasses import asdict
from pathlib import Path

import rx_history
import store

if not getattr(sys, "frozen", False):
    _RX = str(Path(__file__).resolve().parent.parent / "work_rx_rawdata_converter")
    if _RX not in sys.path:
        sys.path.append(_RX)          # 뒤에 붙여 이 폴더의 모듈(shared 등)이 우선하게 한다

RAW_PATTERN = "처방데이터_엑셀_*.xlsx"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp")


def clipboard_text():
    """클립보드의 글자(없으면 ''). Windows 전용."""
    try:
        import ctypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        u.GetClipboardData.restype = ctypes.c_void_p
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalLock.argtypes = [ctypes.c_void_p]
        k.GlobalUnlock.argtypes = [ctypes.c_void_p]
        if not u.OpenClipboard(None):
            return ""
        try:
            handle = u.GetClipboardData(13)              # CF_UNICODETEXT
            if not handle:
                return ""
            ptr = k.GlobalLock(handle)
            try:
                return ctypes.wstring_at(ptr) if ptr else ""
            finally:
                k.GlobalUnlock(handle)
        finally:
            u.CloseClipboard()
    except Exception:
        return ""


def text_paths(text):
    """글자로 복사된 그림 파일 경로들 — 한 줄에 하나, 따옴표(\"C:\\...\")·file:/// 가 붙어 있어도 된다. 실제 있는 그림 파일만."""
    from urllib.parse import unquote, urlparse
    out = []
    for line in (text or "").splitlines():
        s = line.strip().strip('"').strip("'").strip()
        if s.lower().startswith("file:"):
            s = unquote(urlparse(s).path).lstrip("/")
        if s and Path(s).suffix.lower() in IMAGE_SUFFIXES and Path(s).is_file():
            out.append(s)
    return out


def _modules():
    """쓸 때 불러온다 — 창을 띄우거나 알림만 보낼 때는 필요 없다."""
    import capture
    import compare
    import managers
    import reader
    return capture, compare, managers, reader


def is_raw(path):
    """끌어다 놓은 파일이 처방 rawdata 인가(파일 이름으로)."""
    return Path(path).match(RAW_PATTERN)


def _data_url(image):
    if image is None or not image.size:
        return None
    import cv2
    return "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", image)[1].tobytes()).decode("ascii")


def _same(a, b):
    key = lambda c: (c.totals, [(r.seq, r.code, r.price, r.prev_qty, r.qty_out, r.qty_in) for r in c.rows])
    return key(a) == key(b)


class Session:
    def __init__(self):
        self.lock = threading.RLock()
        self._cache = {}                          # 파일 → (수정 시각, 읽은 것)
        self.reset()

    def reset(self):
        with self.lock:
            self.captures, self.fixes = [], {}
            self.biz, self.month, self.pending = "", "", []

    # ---- 파일 위치 ----
    def _settings(self):
        try:
            return json.loads((store.data_dir() / "compare.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def set_file(self, kind, path):
        """kind 'raw'·'master'. path 가 비면 자동으로 되돌린다. 읽을 수 있는 파일만 기억한다."""
        _, _, managers, reader = _modules()
        if path:
            try:
                if kind == "raw":
                    reader.read(path)
                else:
                    managers.load(path)
            except Exception as e:
                return f"{Path(path).name} 을(를) 읽지 못했습니다: {e}"
        d = self._settings()
        d[kind] = str(path or "")
        (store.data_dir() / "compare.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        return None

    def raw_path(self):
        """가장 최근에 받은 rawdata — 바탕화면과, 직접 고른 파일의 폴더에서 이름(받은 시각)이 가장 늦은 것.
        이름이 다른 파일을 직접 골랐으면 그 파일."""
        picked = self._settings().get("raw")
        picked = Path(picked) if picked and Path(picked).is_file() else None
        if picked and not is_raw(picked):
            return picked
        folders = [Path(os.environ.get("SETTLEMENT_RAW_DIR") or Path.home() / "Desktop")]
        if picked:
            folders.append(picked.parent)
        found = [p for d in folders for p in d.glob(RAW_PATTERN)] + ([picked] if picked else [])
        return max(found, key=lambda p: p.name) if found else None

    def master_path(self):
        _, _, managers, _ = _modules()
        picked = self._settings().get("master")
        if picked and Path(picked).is_file():
            return Path(picked)
        if getattr(sys, "frozen", False):         # dist\정산알림.exe 기준의 원래 폴더
            p = Path(sys.executable).resolve().parents[2] / "work_rx_rawdata_converter" / managers.MASTER.name
        else:
            p = managers.MASTER
        return p if p.is_file() else None

    def _load(self, path, loader):
        stamp = path.stat().st_mtime
        hit = self._cache.get(path)
        if not hit or hit[0] != stamp:
            self._cache[path] = (stamp, loader(path))
        return self._cache[path][1]

    # ---- 캡처 ----
    def add(self, source, name):
        """→ dict(ok, error?, different?, duplicate?). 다른 표면 pending 에 두고 different."""
        with self.lock:
            self.pending = []
            return self._add(source, name)

    def _add(self, source, name):
        capture = _modules()[0]
        try:
            new = capture.read(source, name)
        except (OSError, ValueError) as e:
            return dict(ok=False, error=f"{name}: {e}")
        with self.lock:
            if any(_same(new, c) for c in self.captures):
                return dict(ok=True, duplicate=True)
            try:
                capture.merge(self.captures + [new])
            except capture.DifferentTable as e:
                self.pending.append(new)
                return dict(ok=False, different=True, error=str(e))
            self.captures.append(new)
        return dict(ok=True)

    def paste(self):
        """클립보드의 그림(또는 복사한 그림 파일)을 넣는다. 브라우저를 거치지 않아 점이 그대로다."""
        from PIL import Image, ImageGrab
        import numpy as np
        try:
            got = ImageGrab.grabclipboard()
        except (OSError, ValueError) as e:
            return dict(ok=False, error=f"클립보드를 읽지 못했습니다: {e}")
        if isinstance(got, Image.Image):
            rgb = np.asarray(got.convert("RGB"))
            return self.add(rgb[:, :, ::-1].copy(), f"붙여넣기 {len(self.captures) + 1}")
        paths = [p for p in got or [] if Path(p).suffix.lower() in IMAGE_SUFFIXES]
        if not paths:                                    # 탐색기 '경로로 복사' 처럼 글자로 복사된 파일 경로
            paths = text_paths(clipboard_text())
        if not paths:
            return dict(ok=False, error="클립보드에 그림이 없습니다. 입력 화면을 캡처(복사)하거나 그림 파일(또는 파일 경로)을 복사한 뒤 붙여넣어 주세요.")
        return self.add_paths(paths)

    def add_paths(self, paths):
        with self.lock:
            self.pending = []
            results = [self._add(p, Path(p).name) for p in sorted(map(str, paths))]
        errors = [r["error"] for r in results if r.get("error") and not r.get("different")]
        other = next((r for r in results if r.get("different")), None)
        return dict(ok=not errors and not other, error=" / ".join(errors) or (other and other["error"]),
                    different=bool(other), duplicate=all(r.get("duplicate") for r in results))

    def replace(self):
        """지금 것을 지우고, 다른 표라 보류한 캡처들(마지막에 넣은 묶음)로 새로 시작한다."""
        capture = _modules()[0]
        with self.lock:
            waiting = self.pending
            self.reset()
            for new in waiting:
                try:
                    capture.merge(self.captures + [new])
                except capture.DifferentTable:
                    continue                     # 묶음 안에 또 다른 표가 섞여 있으면 먼저 것만
                self.captures.append(new)

    def remove(self, index):
        with self.lock:
            if 0 <= index < len(self.captures):
                self.captures.pop(index)
            if not self.captures:
                self.reset()
            else:
                have = {r.seq for c in self.captures for r in c.rows}
                self.fixes = {k: v for k, v in self.fixes.items() if k[0] in have}

    def fix(self, seq, field, text):
        """못 읽은 칸에 사람이 넣은 값. 빈 글자면 지운다. 틀린 모양이면 오류 문구."""
        capture, _, _, reader = _modules()
        text = str(text).strip()
        with self.lock:
            if field not in capture.VALUES:
                return "고칠 수 없는 항목입니다."
            if not text:
                self.fixes.pop((seq, field), None)
                return None
            if field == "code":
                value = reader.insurance_code(text.replace(" ", ""))
                if not capture._CODE.fullmatch(value):
                    return f"보험코드 모양이 아닙니다: {text}"
            else:
                value = reader.number(text)
                if value is None or value != value or abs(value) == float("inf"):
                    return f"숫자가 아닙니다: {text}"
            self.fixes[(seq, field)] = value
        return None

    # ---- 화면에 줄 내용 ----
    def state(self):
        with self.lock:
            raw, master = None, None
            out = dict(raw=None, master=None, captures=[], table=None, report=None, error=None)
            try:
                capture, compare, managers, reader = _modules()
                raw, master = self.raw_path(), self.master_path()
                out["raw"] = raw and dict(name=raw.name, path=str(raw))
                out["master"] = master and dict(name=master.name, path=str(master))
                out["captures"] = [dict(name=c.name, first=c.rows[0].seq, last=c.rows[-1].seq) for c in self.captures]
                if not self.captures:
                    return out
                read = capture.merge(self.captures)
                merged = capture.merge(self.captures, self.fixes)
                entries, lost = compare.from_capture(merged)
                problems = merged.problems()
                if lost:
                    problems.append(f"보험코드를 못 읽어 비교에서 빠진 순번: {', '.join(map(str, lost))}")
                rows = {r.seq: r for r in read.rows}
                out["table"] = dict(
                    count=len(merged.rows), settle_month=merged.settle_month, problems=problems,
                    verified=merged.verified, hospital_image=_data_url(merged.hospital_image),
                    changed=[f"{s}번 {capture.HEADERS[n]}: {a} → {b}" for s, n, a, b in merged.changed],
                    unread=[dict(seq=s, field=n, label=capture.HEADERS[n], value=self.fixes.get((s, n)),
                                 product=_data_url(rows[s].images.get("product")),
                                 image=_data_url(rows[s].images.get(n))) for s, n in read.unread])
                if raw is None:
                    out["error"] = "rawdata(처방데이터_엑셀_*.xlsx)를 찾지 못했습니다. 바탕화면에 두거나 직접 골라 주세요."
                    return out
                self._compare(out, merged, entries, raw, master, compare, managers, reader)
            except Exception as e:                  # 파일 손상·잠김 등은 화면에 알린다
                out["error"] = f"비교하지 못했습니다: {e}"
            return out

    def _compare(self, out, merged, entries, raw, master, compare, managers, reader):
        lines = self._load(raw, lambda p: reader.read(p).lines)
        book = self._load(master, managers.load) if master else None
        latest = max((x.rx_month for x in lines), default="")
        known = self.month or merged.rx_month
        found = compare.identify(entries, lines, known or None)
        best = None if self.biz else compare.sure(found)
        biz = self.biz or (best.biz if best else "")
        hit = next((c for c in found if c.biz == biz), None)
        month = known or (hit.month if hit else compare.shift(latest, 1) if biz and latest else "")
        names = {x.biz: x.hospital for x in sorted(lines, key=lambda x: x.rx_month)}
        for b, (n, _) in (book.clients.items() if book else ()):
            names.setdefault(b, n)
        out["hospital"] = dict(biz=biz, name=names.get(biz, ""), chosen=bool(self.biz),
                               hits=hit.hits if hit else 0, total=hit.total if hit else 0)
        out["candidates"] = [asdict(c) for c in found[:5]]
        out["hospitals"] = sorted((dict(biz=b, name=n) for b, n in names.items()), key=lambda h: h["name"])
        out["month"] = month
        out["month_from"] = ("직접 지정" if self.month else "화면에서 읽음" if merged.rx_month
                             else "전월수량으로 추정" if hit else "rawdata 다음 달로 추정" if month else "")
        if not biz or not month:
            return
        report = compare.compare(entries, lines, biz, month, book)
        if book is None:
            report.warnings.append("담당자 기준 파일을 찾지 못해 담당자는 표시하지 않았습니다.")
        out["report"] = asdict(report)
        out["report"]["alert_amount"] = compare.ALERT_AMOUNT
        # rawdata 에 이름이 없는 품목은 캡처의 제품명 칸 그림을 보여 준다
        images = {}
        for r in merged.rows:
            if r.code and r.code not in images and any(i.code == r.code and not i.product for i in report.new_items):
                images[r.code] = _data_url(r.images.get("product"))
        out["images"] = images


class RxApi:
    """app.Api 에 섞는 화면용 메서드. 모두 dict(state=..., 그 밖의 결과) 를 돌려준다."""

    def _rx_init(self):
        self._rx, self._rx_on = Session(), False
        self._rx_deleted = {}        # 지운 기록 id → 그때의 비교 결과(지금 작업이 그대로면 다시 저장하지 않는다)

    def _rx_result(self, result=None):
        state = self._rx.state()
        report = state.get("report")
        try:
            if report not in self._rx_deleted.values():
                rx_history.save(state)           # 비교가 끝난 결과는 기록 폴더에 남긴다(실패해도 비교는 계속)
        except OSError:
            pass
        return dict(result or dict(ok=True), state=state, history=rx_history.items(),
                    history_dir=str(rx_history.history_dir()))

    def rx_history(self):
        return dict(ok=True, history=rx_history.items())

    def rx_load(self, ident):
        """기록을 눌러 불러오기 — 저장해 둔 결과 그대로. 지금 작업 중인 캡처는 건드리지 않는다."""
        record = rx_history.load(ident)
        if record is None:
            return dict(ok=False, error="기록을 읽지 못했습니다(파일이 지워졌거나 깨졌습니다).", history=rx_history.items())
        return dict(ok=True, record=record, history=rx_history.items())

    def rx_delete(self, ident):
        """기록 하나 지우기. 지금 작업 중인 비교의 기록이면 결과가 달라지기 전까지 다시 남기지 않는다."""
        record = rx_history.load(ident)
        try:
            deleted = rx_history.delete(ident)
        except OSError as e:
            return dict(ok=False, error=f"기록을 지우지 못했습니다: {e}", history=rx_history.items())
        if deleted and record:
            self._rx_deleted[ident] = self._rx.state().get("report")
        return dict(ok=True, history=rx_history.items())

    def rx_open_history(self):
        """기록 폴더를 탐색기로 연다(아직 없으면 만든다)."""
        folder = rx_history.history_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(folder)
        except OSError as e:
            return dict(ok=False, error=f"폴더를 열지 못했습니다: {e}")
        return dict(ok=True)

    def rx_active(self, on):
        """비교 탭이 열려 있는가 — 창에 놓은 그림을 캡처로 받을지 정한다."""
        self._rx_on = bool(on)
        return dict(ok=True)

    def rx_state(self):
        return self._rx_result()

    def rx_paste(self):
        return self._rx_result(self._rx.paste())

    def rx_drop(self, paths):
        """끌어다 놓은 파일들(그림 = 캡처, 처방데이터 엑셀 = rawdata)."""
        raws = [p for p in paths if is_raw(p)]
        images = [p for p in paths if p not in raws]
        errors = [e for e in (self._rx.set_file("raw", p) for p in raws) if e]
        result = self._rx.add_paths(images) if images else dict(ok=True)
        if errors:
            result = dict(result, ok=False, error=" / ".join(errors + [result.get("error") or ""]).rstrip(" /"))
        return self._rx_result(result)

    def rx_pick_captures(self):
        import webview
        sel = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True,
                                              file_types=("캡처 이미지 (*.png;*.bmp;*.jpg;*.jpeg)",))
        if not sel:
            return self._rx_result(dict(ok=False, cancelled=True))
        return self._rx_result(self._rx.add_paths(sel))

    def rx_pick_file(self, kind):
        import webview
        sel = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("엑셀 (*.xlsx)",))
        if not sel:
            return self._rx_result(dict(ok=False, cancelled=True))
        error = self._rx.set_file(kind, sel[0])
        return self._rx_result(dict(ok=not error, error=error))

    def rx_replace(self):
        self._rx.replace()
        self._rx_deleted.clear()
        return self._rx_result()

    def rx_remove(self, index):
        self._rx.remove(int(index))
        return self._rx_result()

    def rx_reset(self):
        self._rx.reset()
        self._rx_deleted.clear()              # 처음부터 다시 넣은 비교는 새로 남긴다
        return self._rx_result()

    def rx_fix(self, seq, field, text):
        error = self._rx.fix(int(seq), field, text)
        return self._rx_result(dict(ok=not error, error=error))

    def rx_choose(self, biz):
        with self._rx.lock:
            self._rx.biz = str(biz or "")
        return self._rx_result()

    def rx_month(self, month):
        with self._rx.lock:
            self._rx.month = str(month or "")
        return self._rx_result()
