"""제약사 기준 조회: 제약사별 최소 인정금액·신규소액 정산기간 (네오벤타 정산의 제약사_기준.xlsx 를 읽기 전용으로 쓴다).

'스크리닝 필요' 표시용. 파일이 없거나 못 읽으면 빈 결과(표시만 '미확인')로 동작한다.
"""
from pathlib import Path

from names import norm

_HERE = Path(__file__).resolve().parent
CANDIDATES = (
    _HERE.parent / "work_neoventa_settlement" / "data" / "제약사_기준.xlsx",
    Path.home() / "Desktop" / "workspace" / "work_neoventa_settlement" / "data" / "제약사_기준.xlsx",   # exe(임시 폴더)로 실행할 때
    Path.home() / "Desktop" / "제약사_기준.xlsx",
)
SHEET = "제약사별 기준"


def _text(v):
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return f"{int(v):,}원" if v >= 1000 else str(v)
    return str(v).strip()


class Criteria:
    def __init__(self, paths=CANDIDATES):
        self._by_norm = {}
        for p in paths:
            if Path(p).exists():
                try:
                    self._load(p)
                    return
                except Exception:
                    continue

    def _load(self, path):
        import openpyxl
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        try:
            for r in wb[SHEET].iter_rows(min_row=2, values_only=True):
                if r and r[0]:
                    self._by_norm[norm(str(r[0]))] = (_text(r[1] if len(r) > 1 else None),
                                                      _text(r[3] if len(r) > 3 else None))
        finally:
            wb.close()

    def info(self, pharma):
        """(최소금액, 신규기간) 글자. 모르면 '미확인'."""
        mn, per = self._by_norm.get(norm(pharma), ("", ""))
        return mn or "미확인", per or "미확인"
