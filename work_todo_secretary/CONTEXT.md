# 할 일 비서

바탕화면에 사는 호랑이 식빵이 `../work_daily_todo` 의 할 일을 말풍선으로 알려주는 프로그램 (PySide6).

- `brain.py` — 할 말과 말할 때를 정한다. 화면을 모른다. 할 일 앱의 `ledger.py` 를 불러와 같은 규칙으로 분류한다.
- `chat.py` — 말풍선 입력칸의 질문을 Claude Code(`claude -p`, 웹 검색만 허용)에 묻는다. 할 일 목록은 보내지 않는다.
- `history.py` — 질문 기록(`data/history.json`, 최근 300개)과 기록 창.
- `send_app.py` — "Claude로 전송" 로 연 앱의 보내기 버튼을 누른다(pywinauto, 입력칸이 질문과 똑같을 때만).
- `secretary.py` — 캐릭터·말풍선·메뉴·설정·트레이·자동 실행.
- `assets/` — 캐릭터(`tiger.png`)와 눈 감은 그림(`tiger_blink.png`). 두 그림은 크기가 같아야 한다.
- `data/` — `settings.json`(설정·자리), `memo.json`(오늘 말한 알림), `error.log`(오류가 났을 때만).

## 지킬 것

- `todos.json` 에 쓰는 것은 말풍선의 완료 체크뿐이며, 반드시 `ledger.py` 의 `Ledger.set_done` 을 거친다.
  직접 파일을 쓰면 할 일 앱과 서로 덮어써 기록이 사라진다.
- 테스트: `python -m unittest discover -s tests`
