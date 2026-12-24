-- 정원유니어스 홈페이지 개편(261224). Supabase 대시보드 > SQL Editor 에 전체를 붙여넣고 Run 한 번.
-- 여러 번 실행해도 안전하다. 새 글 7개는 모두 임시저장(published=false)이라 사이트에 보이지 않는다.

-- 1) 글 종류 · 버튼 문구 · 추가 출처 칸 (기존 글은 모두 news)
alter table public.posts add column if not exists kind text not null default 'news' check (kind in ('issue','guide','news'));
alter table public.posts add column if not exists cta text not null default '' check (char_length(cta) <= 60);
alter table public.posts add column if not exists extra_sources jsonb not null default '[]'::jsonb check (jsonb_typeof(extra_sources) = 'array');

-- 2) 12월 22일 DK센텔리안 글의 대표 이미지(안내문 캡처)를 자체 기본 이미지로 교체
update public.posts set thumb = 'assets/news_thumbnail_default.webp' where id = 42;

-- 3) 새 글 7개 (임시저장)

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'guide', '재위탁 사전 동의, 아직 시행된 것은 아닙니다',
 '보건복지부가 12월 15일 CSO 관리 방안을 논의했습니다. 재위탁할 때 원래 위탁한 쪽의 사전 동의를 받는 방안과, 리베이트 처벌 이력이 있는 사람의 신고를 제한하는 방안이 포함됐습니다.',
 '보건복지부가 12월 15일 CSO 관리 방안을 논의했습니다. 재위탁할 때 원래 위탁한 쪽의 사전 동의를 받는 방안과, 리베이트 처벌 이력이 있는 사람의 신고를 제한하는 방안이 포함됐습니다.

확정된 시행일은 아직 나오지 않았습니다. 지금은 아래 세 가지를 점검해 두세요.

- 내 계약이 몇 단계 재위탁인지
- 위탁계약서에 품목별 수수료율과 계약 기간이 적혀 있는지
- 신고증, 교육 수료증, 계약서를 바로 꺼낼 수 있는지',
 '계약 상황, 카카오톡으로 상담하기', 'KDI 경제교육·정보센터', 'https://eiec.kdi.re.kr/policy/materialView.do?num=291328', '[{"name": "히트뉴스", "url": "https://www.hitnews.co.kr/news/articleView.html?idxno=58284"}]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-guide3', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'guide', 'CSO 딜러, 처음 시작할 때 거치는 6단계',
 '신고증을 받기 전에 신규교육을 들으면 인정되지 않으니 순서에 주의하세요.',
 '1. 사업자등록을 합니다.
2. CSO 신고 안내 영상을 보고 확인증을 발급받습니다.
3. 영업소 소재지 관할 보건소에 신고 서류를 냅니다.
4. 의약품 판촉영업 신고증을 받습니다.
5. 신고증 발급일부터 3개월 안에 신규교육 24시간을 이수합니다.
6. 교육 수료증을 보건소에 제출합니다.

신고증을 받기 전에 신규교육을 들으면 인정되지 않으니 순서에 주의하세요. 신규교육 다음 해부터는 매년 8시간의 보수교육을 받아야 합니다. 구비서류는 관할 보건소에 먼저 확인하세요.',
 '신고 준비, 카카오톡으로 상담하기', '한국제약바이오협회 컴플라이언스교육원', 'https://www.kpbma-cpedu.com/', '[{"name": "파주시보건소 안내", "url": "https://clinic.paju.go.kr/user/board/BD_board.view.do?seq=20241017162827862&bbsCd=2001&q_ctgCd=1014"}]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-guide2', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'guide', '정원유니어스의 정산은 이렇게 진행됩니다',
 'CSO 법인을 고를 때는 수수료율만큼 정산 방식이 중요합니다. 정원유니어스는 월 2회 정산하며, 정산 일정은 상황에 맞춰 유연하게 협의할 수 있습니다.',
 'CSO 법인을 고를 때는 수수료율만큼 정산 방식이 중요합니다. 정원유니어스는 월 2회 정산하며, 정산 일정은 상황에 맞춰 유연하게 협의할 수 있습니다.

1. 실적 접수·마감: 마감일은 제약사마다 다릅니다. 거래하시는 제약사에 맞춰 안내해 드립니다.
2. 내역 검토: 계약서 기준으로 내역을 확인합니다.
3. 정산 안내: 정산 내역을 1:1로 보내드립니다.
4. 수수료 지급: 월 2회 정산을 기본으로, 협의한 일정에 맞춰 확정 금액을 지급합니다.

자주 묻는 질문
- 마감일은 언제인가요? → 제약사마다 다르므로 상담할 때 거래 제약사별로 안내해 드립니다.
- 정산 일정을 조정할 수 있나요? → 네, 월 2회를 기본으로 협의할 수 있습니다.
- 수수료에서 차감되는 금액이 있나요? → 정산 수수료 차감 없이 계약서대로 정산합니다.',
 '정산 조건, 카카오톡으로 상담하기', '', '', '[]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-guide1', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'issue', '4개월 동안 실적 증빙이 없으면, 내 거래처가 열릴 수도 있습니다',
 '4개월 연속 EDI 자료가 없는 처방처를 다른 CSO도 영업할 수 있게 바꾸는 제약사가 보도됐습니다. 오래 비어 있는 거래처가 있는지 점검해 보세요.',
 '',
 '거래처 관리, 카카오톡으로 상담하기', '데일리팜 2026.12.03', 'https://dailypharm.com/user/news/345193', '[]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-card4', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'issue', 'EDI 자료, 엑셀로 정리해 내면 인정되지 않을 수 있습니다',
 '수기 자료나 엑셀·워드로 다시 만든 자료 대신 원본 또는 원본 촬영본만 받는 제약사가 보도됐습니다. 제출 전에 제약사별 기준을 확인하세요.',
 '',
 '증빙 준비, 카카오톡으로 상담하기', '데일리팜 2026.12.03', 'https://dailypharm.com/user/news/345193', '[]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-card3', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'issue', 'CSO 수수료, 내리는 곳만 있는 건 아닙니다',
 '약가인하를 앞두고 수수료를 낮추는 제약사가 있는 반면, 최근 한 달 사이 조건을 높인 곳도 보도됐습니다. 요율만 보지 말고 정산 제외 기준과 적용 기간도 함께 비교하세요.',
 '',
 '확인할 항목, 카카오톡으로 상담하기', '뉴데일리 2026.12.16', 'https://biz.newdaily.co.kr/site/data/html/2026/12/16/2026121650104.html', '[]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-card2', false)
on conflict (src_key) do nothing;

insert into public.posts (date, kind, title, summary, body, cta, source, link, extra_sources, thumb, src_key, published) values
('2026-12-24', 'issue', '월 10만원 미만 거래처, 내년부터 정산에서 빠질 수 있습니다',
 '일부 제약사가 2027년부터 월 처방실적 10만원 미만 거래처를 수수료 정산에서 제외한다고 보도됐습니다. 소액 거래처가 많다면 정산 조건을 미리 확인해 보세요.',
 '',
 '내 거래처 상황, 카카오톡으로 상담하기', '뉴데일리 2026.12.16', 'https://biz.newdaily.co.kr/site/data/html/2026/12/16/2026121650104.html', '[]'::jsonb,
 'assets/news_thumbnail_default.webp', 'doc261224-card1', false)
on conflict (src_key) do nothing;

-- 확인: 아래 결과가 issue 4, guide 3, news 41 이상이면 정상
select kind, published, count(*) from public.posts group by 1, 2 order by 1, 2;
