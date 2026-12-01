"""사진 프로그램(work_photo_rename)과 함께 쓰는 모듈 — 장부(ledger: 작업 엑셀·상태 규칙), 마감폴더(closing: 파일 위치),
이름(names).

엑셀 열·상태·이월·폴더 규칙은 그쪽 한 곳에만 있다. exe 에는 함께 묶인다(build.bat 의 --paths).
"""
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    _SHARED = str(Path(__file__).resolve().parent.parent / "work_photo_rename")
    if _SHARED not in sys.path:
        sys.path.append(_SHARED)          # 뒤에 붙여 이 폴더의 모듈이 우선하게 한다

import closing  # noqa: E402
import ledger   # noqa: E402
import names    # noqa: E402

__all__ = ["closing", "ledger", "names"]
