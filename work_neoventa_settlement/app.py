"""네오벤타 정산문서 — 원본 하나로 한 번에 정산."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

import uihelp
from core import auto
from core import converter as conv
from core.utils import desktop_dir

uihelp.page_setup("네오벤타 정산문서")

if not uihelp.require_ready():
    st.page_link("pages/5_초기_설정.py", label="초기 설정으로", icon="⚙️")
    st.stop()

settings = uihelp.load_settings()


def newest(pattern: str) -> str:
    """바탕화면과 정산관련 폴더에서 가장 최근 파일."""
    roots = [desktop_dir(), desktop_dir() / "정산관련", desktop_dir() / "정산관련" / "네오벤타정산"]
    found = [p for r in roots if r.is_dir() for p in r.glob(pattern) if not p.name.startswith("~$")]
    return str(max(found, key=lambda p: p.stat().st_mtime)) if found else ""


# 지난번 파일이 없으면 알아서 찾아 둔다.
for key, pattern in (
    ("auto_final", "정원유니어스 판매정산내역*네오벤타*.xlsx"),
    ("auto_history", "*네오벤타 처방내역*.xlsx"),
):
    if not Path(settings.last_paths.get(key) or "?").exists():
        settings.last_paths[key] = newest(pattern)

st.subheader("① 처방데이터 원본 넣기")
raw_path = uihelp.path_input("처방데이터 원본 (전체 거래처)", "auto_raw", remember=False)

with st.expander("이어서 쓸 지난 파일 (자동으로 찾아 둡니다)"):
    final_path = uihelp.path_input("지난 정산내역", "auto_final")
    history_path = uihelp.path_input("지난 네오벤타 처방내역 (없으면 비워 두기)", "auto_history")

if final_path is None:
    st.info("지난 정산내역 파일을 위에서 골라 주세요.")
    st.stop()
if raw_path is None:
    st.stop()

try:
    in_raw = auto.raw_clients(raw_path)
    clients, unknown = auto.split_clients(in_raw)
    master_path = auto.manager_master()
except Exception as exc:  # noqa: BLE001
    st.error(f"파일을 읽지 못했습니다: {exc}")
    st.stop()

st.subheader("② 네오벤타 거래처")
st.caption(f"담당자 기준 파일에서 담당자가 네오벤타인 거래처 **{len(clients)}곳**을 가져옵니다: "
           + ", ".join(sorted(clients.values())))
st.code(str(master_path), language=None, wrap_lines=True)
if unknown:
    with st.expander(f"담당자 기준 파일에 담당자가 없는 거래처 {len(unknown)}곳 (이번 정산에서 빠집니다)"):
        st.write(", ".join(sorted(unknown.values())))
if not clients:
    st.warning("이번 원본에 네오벤타 거래처가 없습니다.")
    st.stop()

if st.button("처방내역 + 정산서 만들기", type="primary", use_container_width=True):
    ctx = conv.ConvertContext(
        master=uihelp.load_master(refresh=True),
        settings=settings,
        rate_table=uihelp.load_rate_table(refresh=True),
    )
    try:
        with st.spinner("만드는 중입니다..."):
            report = auto.run(raw_path, clients, ctx, final_path, history_path)
    except PermissionError as exc:
        st.error(f"엑셀에서 열려 있는 파일을 닫고 다시 눌러 주세요: {exc.filename}")
    except Exception as exc:  # noqa: BLE001
        st.exception(exc)
    else:
        settings.last_paths["auto_history"] = str(report.history_path)
        if report.settlement_path:
            settings.last_paths["auto_final"] = str(report.settlement_path)
        settings.save()
        uihelp.invalidate()
        st.session_state["report"] = report

report = st.session_state.get("report")
if report:
    st.success("바탕화면에 저장했습니다.", icon="✅")
    for path in (report.history_path, report.settlement_path):
        if path and st.button(f"📂 {path.name} 열기", key=f"open_{path.name}"):
            os.startfile(path)
    if report.months:
        frame = pd.DataFrame(report.months)
        for column in ("금액", "확정금액"):
            frame[column] = frame[column].map(uihelp.money)
        st.dataframe(frame, use_container_width=True, hide_index=True)
    if report.checks:
        st.subheader(f"확인해 볼 것 {len(report.checks)}건 (이미 반영했습니다)")
        checks = pd.DataFrame(report.checks).drop_duplicates()
        st.dataframe(checks, use_container_width=True, hide_index=True)
        st.caption("값이 틀렸으면 '기준정보 관리'에서 고친 뒤 버튼을 다시 누르면 됩니다.")
