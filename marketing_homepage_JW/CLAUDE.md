# CLAUDE.md (marketing_homepage_JW 폴더 전용)

정원유니어스 홈페이지 리뉴얼 작업 폴더. 이 폴더 안에서만 적용되는 규칙.

## 자동 실행 규칙

- HTML을 만들거나 수정하면, 사용자가 따로 말하지 않아도 **완료 후 자동으로 Chrome에 띄운다.**
- 띄우기 전에 `open_site.bat`이 최신 버전 파일을 가리키는지 확인하고, 아니면 먼저 고친다. (`.html` 기본 앱이 없는 PC라 더블클릭 불가 → bat 사용)
- 실행 후 창 제목(`Get-Process chrome`의 MainWindowTitle)으로 떴는지 확인하고 보고한다. 화면 내용을 직접 못 봤으면 그렇게 말한다.
- 띄우기 전에 Playwright 캡처로 먼저 검증한다 (루트 CLAUDE.md의 "참고 자료는 실제로 보고 나서 작업" 규칙 그대로).

## 파일/버전

- 새 버전은 `index_(yymmdd)_...html`로 저장하고 이전 버전은 보존한다. 같은 날 여러 번이면 `261106b`, `261106c`처럼 뒤에 알파벳.
- 섹션 번호는 화면의 좌상단 표 기준으로 부른다 (1 히어로, 2 소개 슬로건, 3 서비스 카드, 4 정산 프로세스, 4-1 티커, 5 선택 이유 카드, 6 제약사 네트워크, 7 FAQ, 8 CSO 소식, 9 문의, 10 푸터).
## 게시판(CSO 업계 소식) 구조

- 데이터: `news/posts.json`(원본) → `news/posts.js`(`window.POSTS`, 화면이 읽음). 둘 다 `admin_server.py`가 같이 갱신하므로 **직접 수정하지 말 것**(수정했다면 `python admin_server.py --build`).
- 화면: `news.html`(목록, 4열·12개/페이지·페이지네이션), `news_view.html?id=`(상세), 홈 8번 섹션은 최신 3개 + `더보기 ›`→`news.html`.
- 홈은 `index.html` 하나다(2026-12-24). `HOME_URL`은 `/`이고 옛 `index_*` 주소는 `vercel.json` redirects가 `/`로 넘긴다.
- 글 종류(`kind`: issue/guide/news), 버튼 문구(`cta`), 추가 출처(`extra_sources`)는 `news/supabase_261224.sql`로 추가. 공용 코드 `news/kinds.js`를 화면과 `api/`가 같이 쓴다. 임시저장은 `published=false`.
- 딜러 모집 글(issue·guide)은 `guide.html`(딜러 안내)과 홈 7-1 영역, 업계 뉴스만 `news.html`·`/news`. 딜러 카드는 카카오톡으로 바로 보내지 않고 상세 글 → 하단 상담 버튼(2026-12-24 사용자 결정, 개편안 3장의 "카드 클릭 → 카카오톡"보다 우선).
- 신규 딜러 문의: `apply.html` → `api/apply.js`가 Supabase `inquiries` 표에 저장(`news/supabase_inquiries.sql`, 방문자는 넣기만). 관리자 화면에서 `연락 완료`/삭제, PC 알림은 `../tools_dealer_inquiry_alert/alert.pyw`(시작프로그램 등록, 미확인 1시간마다). 수집 항목을 바꾸면 `privacy.html`도 같이 고칠 것.
- '정산·수수료 소식'(kind=issue): `../tools_dealer_inquiry_alert/alert.pyw` 가 하루 한 번(06시 이후 첫 실행) `draft.py` 로 초안을 만들어 임시저장하고 확인 창을 띄운다(2026-12-24). 게시는 사용자가 관리자에서 `공개하기`. 자동 게시로 바꾸지 말 것(사용자 결정).
- `partner_draft.html`(파트너 모집 초안)은 `[입력 필요]`가 남아 있는 동안 배포 제외 상태로 둔다.
- 관리자: `admin_start.bat` 더블클릭 → `http://127.0.0.1:8787/admin.html` (등록/수정/삭제, 썸네일은 `assets/news/`에 저장). 포트 **8765는 tools_program_board 서버가 사용 중이라 쓰면 안 됨**(8787 사용). Windows에서 `allow_reuse_address`를 켜면 포트가 겹쳐 열리니 끈 채로 둘 것.
- 썸네일: 등록 시 올린 이미지를 그대로 사용(표시는 4:3 크롭). 파일명은 `assets/news/<id>_<시각>.jpg`(교체할 때마다 새 이름 → 캐시 방지, 이전 파일 삭제). `assets/news_thumbnail_0*.jpg`로 시작하는 기존 3개 글은 **임시 이미지**이며, 관리자 목록의 `썸네일 교체` 버튼으로 바꾼다(관리자에서 올린 이미지가 아니면 `임시 이미지` 배지가 뜸).
- 한계: 이 구조는 **내 PC에서만** 글이 저장된다. 실제 웹 호스팅에 올리면 관리자 업로드는 동작하지 않으므로 별도 백엔드/서비스가 필요하다.
- 테스트할 때는 `posts.json`을 건드리지 말고(가짜 글은 Playwright route로 주입), 시험 등록 글은 끝나면 삭제해 원상복구한다.

- 브랜드: 메인색 #003C24, 로고는 `assets/logo.png`(대시보드 아이콘). 정산 4단계 문구는 2026-11-11 사용자가 확정(접수·마감 / 내역 검토 / 정산 안내 / 수수료 지급).

## 검색·AI 최적화(GEO) 구조 (2026-11-10)

- 기사 상세·목록·사이트맵은 **Vercel 서버 함수**(`api/*.js`)가 서버에서 미리 그려 응답한다: `/news/번호`(article.js), `/news`(list.js), `/sitemap.xml`(sitemap.js). 연결은 `vercel.json`의 rewrites. 공용 코드는 `api/_lib.js`. 공개된 글만 공개용 키로 읽고 CDN이 5분 보관한다(공개해도 재배포 불필요, 최대 5분 지연).
- 사용자가 보는 화면은 그대로 `news.html`/`news_view.html?id=`(자바스크립트 렌더링). 두 화면의 `canonical`은 `/news`, `/news/번호`로 서버 렌더 쪽에 모은다. 머리말/바닥글/메뉴를 바꾸면 `api/_lib.js`의 `layout()`도 같이 고칠 것.
- 도메인을 연결하면 바꿀 곳: `api/_lib.js`의 `SITE`(또는 Vercel 환경변수 `SITE_URL`), 홈 모든 버전의 `index.html` og/canonical/JSON-LD, `news.html`·`news_view.html`의 정적 메타, `robots.txt`, `llms.txt`.
- 로컬 시험: `api/`를 직접 Node로 불러 시험했다(`vercel dev` 불필요). 정적 `sitemap.xml` 파일을 두면 rewrites보다 파일이 우선될 수 있으니 만들지 말 것.

## 자동 등록(2026-11-17 변경)

- GitHub Actions `daily-news`(월·수·금 07:00 KST)가 `news_auto/auto_post.py`로 CSO 기사 1건을 **자체 기본 썸네일로 바로 공개** 등록한다(2026-12-24 변경: 언론사 사진은 사용 허락 문제로 가져오지 않음). `news_auto/og_image.py`는 더 이상 자동 등록에서 쓰지 않는다. 커밋·push 해야 Actions 에 반영된다.
- 구글 뉴스 주소 풀이 로직은 `api/_og.js`(관리자 버튼)와 `og_image.py`(자동 등록) 두 곳에 같은 방식으로 있다. 한쪽을 고치면 다른 쪽도 확인할 것.
- 관리자 `기사 후보` 패널(2026-11-17): `api/candidates.js`(관리자 전용)가 후보 사이트 API에서 60점 이상 기사를 가져오고, `admin.html`에서 `이 기사 올리기`를 누르면 폼에 채워 직접 등록한다. 등록 시 `src_key`(원문 링크)·점수·분류가 같이 저장돼 자동 등록과 중복되지 않는다.
