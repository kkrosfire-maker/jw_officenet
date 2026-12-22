# 할 일 비서

바탕화면에 사는 호랑이 식빵이 `../work_daily_todo` 의 할 일을 말풍선으로 알려주는 프로그램 (PySide6).

- `brain.py` — 할 말과 말할 때를 정한다. 화면을 모른다. 할 일 앱의 `ledger.py` 를 불러와 같은 규칙으로 분류한다.
- `secretary.py` — 캐릭터·말풍선·메뉴·설정·트레이·자동 실행.
- `assets/` — 캐릭터(`tiger.png`)와 눈 감은 그림(`tiger_blink.png`). 두 그림은 크기가 같아야 한다.
- `data/` — `settings.json`(설정·자리), `memo.json`(오늘 말한 알림), `error.log`(오류가 났을 때만).

## 지킬 것

- `todos.json` 은 **읽기만** 한다. 할 일 앱이 목록을 메모리에 들고 통째로 저장하므로, 밖에서 쓰면 서로 덮어써 기록이 사라진다.
  비서에서 완료 체크를 하게 하려면 할 일 앱 쪽에 요청을 받는 통로를 먼저 만들어야 한다.
- 테스트: `python -m unittest discover -s tests`
