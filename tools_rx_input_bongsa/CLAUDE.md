# 인천의료사회봉사회 진료기록 프로그램 (v1.6)

노트북 1대가 서버(Flask + SQLite, 포트 5070), 같은 와이파이의 기기들이 브라우저로 접속.

- `main.py` 실행 창, `app.py` 라우트, `db.py` 저장, `reports.py` 통계·엑셀·진료기록부 출력, `static/` 화면, `firewall.py` 서버 창의 방화벽 허용 버튼
- 인쇄: 원본 docx 양식에 값을 채우고 서버 PC 의 Word 로 PDF 변환(Word 없으면 docx 다운로드).
  `reports.build_docx` 는 양식의 문단·칸 순서에 의존하므로 양식을 바꾸면 함께 고치고 PDF 를 눈으로 확인.
- 빌드: `python build.py` → `dist/진료기록.exe`
- **환자 자료는 `dist/data/` 에 있다. 지우거나 덮어쓰지 말 것** (`dist` 통째 삭제 금지).
  테스트는 환경변수 `BONGSA_DATA` 로 임시 폴더를 지정하고 가상 데이터만 사용.
- 저장소가 PUBLIC 이므로 환자 자료는 커밋 금지 (`.gitignore` 확인).
- 구분 단위는 **봉사 목록 = 날짜 + 지역**(예: 2026.01.10 장봉도). 환자는 지역에 속하고 **No. 는 지역별 1번부터, 주민은 다음 봉사에도 같은 번호**.
  진료는 `진료일 + 환자 지역` 목록에 자동으로 들어가며, 없으면 목록이 생긴다(`db.save_visit`).
- 검사결과(X-ray·초음파·혈액검사): 사진·PDF 원본은 `data/exams/`, 목록은 `exams`·`exam_files` 표. 삭제는 `db.delete_exam`·`db.delete_patient` 로 해야 원본 파일도 지워진다.
- 시험 실행: `test_run.bat` (`pythonw main.py --test`) — 서버 창·비밀번호 없음, 127.0.0.1 만 접속, 자료는 `dist/data`.
  화면(static) 수정은 새로고침만, 파이썬 수정은 프로세스 재시작 필요. 현장용은 exe.
