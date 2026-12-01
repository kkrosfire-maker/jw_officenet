# 정산 알림 — 용어집

작업 엑셀·상태·마감폴더·처방월/입력월 용어는 `work_photo_rename/CONTEXT.md` 와 같다(두 프로그램이 그 모듈을 함께 쓴다).

## 도메인

- **마감표** — 달마다 받는 제약사 통계 마감일정 이미지. 읽은 그대로(날짜·이름·시각·공지)를 저장하고, 제약사 연결은 보여줄 때마다 계산한다.
- **이름 규칙** — 사용자가 넣는 세 가지 규칙(`rules.json`, '확인 필요' 탭). **이름 고치기**(잘못 읽힌 이름 → 바른 이름), **같은 회사**(마감표 이름 → 엑셀 제약사, `-` = 거래 없음), **같은 마감일**(마감표에 안 적히는 제약사 → 날짜를 따를 제약사).
- **달력 칸** — 하루의 완료/전체 수, 담당자별 미처리, 제약사 줄, 기한 지남 여부.

## 모듈 (아키텍처)

- **schedule** — 마감일정과 제약사의 연결. 화면 계산은 `link` 만 부른다. 이름 보정·규칙은 여기에만 둔다.
- **core** — 화면에 보여줄 내용 계산(목록·요약·달력 칸 `month_calendar`). 창·파일 없음. `ui.html` 은 달력을 그리기만 한다.
- **store** — 월별 마감일정·이름 규칙·마감표 이미지 보관.
- **shared** — `work_photo_rename` 의 ledger(장부)·closing(마감폴더)·names 를 가져오는 곳.
- **deadline_ocr / title_render** — 마감표 이미지 읽기 / 제목 바꿔 내보내기.
- **rx_compare** — '통계 비교' 탭. `../work_rx_rawdata_converter` 의 capture·compare·managers·reader 를 잇기만 한다
  (읽기·비교 규칙은 그쪽에만). 넣은 캡처는 창이 열린 동안만 기억, rawdata·담당자 파일 위치는 `compare.json`.
  창에 놓은 그림은 이 탭이 열려 있을 때만 캡처로 받고, 다른 탭에서는 마감표로 읽는다.
  그쪽을 고치면 두 폴더의 시험을 돌리고 exe 를 다시 만든다(build.bat 의 --paths).
- 시험: `python -m unittest discover -s tests -t .` (실제 폴더를 보지 않도록 `JW_CLOSE_ROOT`·`SETTLEMENT_CHECKER_DIR` 를 임시 폴더로)
