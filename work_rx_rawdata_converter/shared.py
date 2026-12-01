"""사진 프로그램(work_photo_rename)과 함께 쓰는 모듈 — 마감폴더 위치(closing), 이름 판단(names).

폴더·이름 규칙은 그쪽 한 곳에만 있다. exe 를 만들 때는 --paths 로 함께 묶는다.
"""
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    _SHARED = str(Path(__file__).resolve().parent.parent / "work_photo_rename")
    if _SHARED not in sys.path:
        sys.path.append(_SHARED)          # 뒤에 붙여 이 폴더의 모듈이 우선하게 한다

import closing  # noqa: E402
import names    # noqa: E402

__all__ = ["closing", "names"]
