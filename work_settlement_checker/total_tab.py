"""'전체 통계 비교' 탭 — 화면과 work_rx_rawdata_converter/total_stats 를 잇는다. 담당자 바꾸기·시트·피벗 규칙은 그쪽에만 있다.

rawdata 를 넣으면 영업담당자를 바꿔 통합 파일에 yy.mm 시트로 쌓고 피벗을 갱신한다.
같은 달 시트가 이미 있으면 덮어쓸지 화면에서 먼저 묻는다.
"""
import os
import sys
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
                    check=self._tot_check, people=people)

    def total_check(self):
        """통합 파일의 가장 최근 시트를 훑어 급변·빠진 병원·품목을 찾는다."""
        ts = _ts()
        if not ts.TOTAL_FILE.exists():
            return dict(ok=True, check=None)
        import total_check
        try:
            self._tot_check = total_check.to_dict(total_check.run(ts.TOTAL_FILE))
        except (ValueError, OSError, KeyError) as e:
            return dict(ok=False, error=f"오류 확인을 하지 못했습니다: {e}")
        return dict(ok=True, check=self._tot_check)

    def total_assign(self, entries):
        """담당자를 못 찾은 항목에 화면에서 고른 담당자를 기준 파일에 적고, 방금 넣은 rawdata 를 다시 변환한다."""
        import managers
        last = self._tot_last or {}
        raw = last.get("raw_path", "")
        if not raw or not Path(raw).is_file():
            return dict(ok=False, error="방금 넣은 rawdata 파일을 찾을 수 없습니다. 담당자는 저장하지 않았습니다. rawdata 를 다시 넣어 주세요.")
        try:
            done = managers.add_assignments(entries)
        except (ValueError, OSError) as e:
            return dict(ok=False, error=str(e))
        if not done["clients"] and not done["items"]:
            return dict(ok=False, error="저장할 담당자가 없습니다(담당자 칸이 비었거나 이미 기준 파일에 있습니다).")
        r = self.total_run(raw, True)
        r["saved"] = done
        return r

    def total_pick_path(self):
        """파일 선택 창 — 고른 경로(취소하면 '')만 돌려준다. 처리는 total_run 이 한다(화면이 '처리 중'을 먼저 보이게)."""
        import webview
        sel = self._window.create_file_dialog(webview.OPEN_DIALOG, file_types=("엑셀 (*.xlsx)",))
        return sel[0] if sel else ""

    def total_run(self, path, replace=False):
        ts = _ts()
        try:
            prep = ts.prepare(path)
            if not replace and ts.sheet_exists(prep):
                return dict(ok=False, duplicate=prep.sheet_name, path=str(path))
            res = ts.add_month(path, replace=bool(replace), prep=prep)
        except (ts.TotalStatsError, ts.reader.MissingColumns, ValueError, OSError) as e:
            return dict(ok=False, error=str(e))
        self._tot_last = summary(res)
        self._tot_check = None
        self.total_check()                      # 못 읽어도 변환 결과는 그대로 보여 준다
        return self.total_state()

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
