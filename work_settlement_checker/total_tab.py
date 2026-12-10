"""'전체 통계 비교' 탭 — 화면과 work_rx_rawdata_converter/total_stats 를 잇는다. 담당자 바꾸기·시트·피벗 규칙은 그쪽에만 있다.

rawdata 를 넣으면 기준 데이터(1년치)와 비교해 새 것·다른 것을 보여 주고, 사용자가 확인한 것만 기준 데이터에 반영한다.
반영한 기준 데이터 전체를 영업담당자를 바꿔 통합 파일의 yy.mm 시트로 만들고 피벗을 갱신한다.
"""
import dataclasses
import os
from pathlib import Path

import rx_compare            # 이 import 가 ../work_rx_rawdata_converter 를 경로에 넣는다


def _ts():
    import total_stats
    return total_stats


def is_raw_name(path):
    return Path(path).suffix.lower() == ".xlsx"


def summary(res):
    """Result → 화면용 dict."""
    p = res.prepared
    return dict(
        sheet=p.sheet_name, rows=len(p.rows), changed=p.changed, replaced=res.replaced,
        raw=Path(p.path).name, raw_path=str(p.path), target=str(res.target),
        desktop_copy=str(res.desktop_copy) if res.desktop_copy else "",
        unmatched=[dict(kind=m.kind, hospital=m.hospital, biz=m.biz, code=m.code, product=m.product, why=m.why,
                        count=m.count, amount=m.amount) for m in p.unmatched],
        conflicts=[dict(biz=b, name=n, first=a, second=c) for b, n, a, c in p.conflicts],
        problems=[dict(row=n, why=w) for n, w in p.problems[:20]], problem_count=len(p.problems))


class TotalApi:
    """app.Api 에 섞는 화면용 메서드."""

    def _tot_init(self):
        self._tot_on, self._tot_last, self._tot_check = False, None, None
        self._tot_pending = None            # (넣은 파일, 비교 결과) — 사용자가 확인하기 전

    def total_active(self, on):
        self._tot_on = bool(on)
        return dict(ok=True)

    def total_state(self):
        ts = _ts()
        target = ts.TOTAL_FILE
        sheets = []
        if target.exists():
            try:
                sheets = ts._existing_sheets(target)
            except Exception:
                pass
        try:
            import managers
            people = managers.known_managers(managers.load())
        except Exception:
            people = []
        return dict(ok=True, file=str(target), exists=target.exists(), sheets=sheets, last=self._tot_last,
                    check=self._tot_check, people=people, pending=self._pending_view())

    def _pending_view(self):
        if not self._tot_pending:
            return None
        path, diff = self._tot_pending
        return dict(raw=Path(path).name, changes=[dataclasses.asdict(c) for c in diff.changes],
                    absent=[dataclasses.asdict(c) for c in diff.absent], problem_count=len(diff.problems))

    def total_check(self):
        """급변·빠진 병원·품목을 찾는다. 월 시트는 최근 몇 달뿐이라 기준 데이터 전체를 훑는다."""
        ts = _ts()
        if not ts.TOTAL_FILE.exists():
            return dict(ok=True, check=None)
        import baseline
        import total_check
        try:
            if baseline.FILE.is_file():
                full = ts.prepare(baseline.FILE, months=None)
                result = total_check.check(total_check.rows_of(full.header, full.rows, full.sheet_name), full.sheet_name)
            else:
                result = total_check.run(ts.TOTAL_FILE)
            import total_status
            check = total_check.to_dict(result)
            books = total_status.load_books(check.get("rx_shown") or [], self._work_file)
            self._tot_check = total_status.annotate(check, books)
        except (ValueError, OSError, KeyError) as e:
            return dict(ok=False, error=f"오류 확인을 하지 못했습니다: {e}")
        return dict(ok=True, check=self._tot_check)

    def total_assign(self, entries):
        """담당자를 못 찾은 항목에 화면에서 고른 담당자를 기준 파일에 적고, 기준 데이터를 다시 변환한다."""
        import baseline
        import managers
        if not baseline.FILE.is_file():
            return dict(ok=False, error="기준 데이터가 없습니다. 담당자는 저장하지 않았습니다.")
        try:
            done = managers.add_assignments(entries)
        except (ValueError, OSError) as e:
            return dict(ok=False, error=str(e))
        if not done["clients"] and not done["items"]:
            return dict(ok=False, error="저장할 담당자가 없습니다(담당자 칸이 비었거나 이미 기준 파일에 있습니다).")
        try:
            self._tot_build(baseline.FILE, (self._tot_last or {}).get("raw", baseline.FILE.name))
        except self._tot_errors() as e:
            return dict(ok=False, error=str(e))
        r = self.total_state()
        r["saved"] = done
        return r

    def total_pick_path(self):
        """파일 선택 창 — 고른 경로(취소하면 '')만 돌려준다. 처리는 total_run 이 한다(화면이 '처리 중'을 먼저 보이게)."""
        import webview
        sel = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("엑셀 (*.xlsx)",))
        return sel[0] if sel else ""

    def _tot_errors(self):
        ts = _ts()
        return (ts.TotalStatsError, ts.reader.MissingColumns, ValueError, OSError)

    def _tot_build(self, source, label):
        """source(합친 기준 데이터) → 통합 파일의 월 시트·피벗·오류 확인."""
        ts = _ts()
        res = ts.add_month(source, replace=True, prep=ts.prepare(source))
        self._tot_last = dict(summary(res), raw=label)
        self._tot_check = None
        self.total_check()                      # 못 읽어도 변환 결과는 그대로 보여 준다

    def total_run(self, path):
        """넣은 rawdata 를 기준 데이터와 비교만 한다. 아무 파일도 바꾸지 않는다."""
        import baseline
        self._tot_pending = None
        if not baseline.FILE.is_file():
            return dict(ok=False, error=f"기준 데이터가 없습니다: {baseline.FILE}")
        try:
            diff = baseline.compare(baseline.FILE, path)
        except self._tot_errors() as e:
            return dict(ok=False, error=str(e))
        self._tot_pending = (str(path), diff)       # 바뀐 것이 없어도 파일은 만들 수 있게 둔다
        r = self.total_state()
        if not diff.changes:
            r["same"] = True
        return r

    def total_cancel(self):
        self._tot_pending = None
        return self.total_state()

    def total_apply(self, keys):
        """사용자가 확인한 항목만 기준 데이터에 반영하고 통합 파일을 다시 만든다. 실패하면 기준 데이터는 그대로다."""
        import baseline
        if not self._tot_pending:
            return dict(ok=False, error="반영할 비교 결과가 없습니다. rawdata 를 다시 넣어 주세요.")
        path = self._tot_pending[0]
        merged = baseline.FILE.with_name("기준데이터_새.xlsx")
        try:
            baseline.merge(baseline.FILE, path, keys, merged)
            self._tot_build(merged, Path(path).name)
            baseline.commit(merged)
            self._tot_check = None
            self.total_check()
        except self._tot_errors() as e:
            return dict(ok=False, error=str(e))
        finally:
            merged.unlink(missing_ok=True)
        self._tot_pending = None
        r = self.total_state()
        r["applied"] = len(keys)
        return r

    def total_open(self, which):
        ts = _ts()
        last = self._tot_last or {}
        path = {"file": str(ts.TOTAL_FILE), "copy": last.get("desktop_copy", ""), "folder": str(ts.TOTAL_DIR)}.get(which, "")
        if not path or not Path(path).exists():
            return dict(ok=False, error="열 파일이 아직 없습니다.")
        try:
            os.startfile(path)
        except OSError as e:
            return dict(ok=False, error=f"열지 못했습니다: {e}")
        return dict(ok=True)
