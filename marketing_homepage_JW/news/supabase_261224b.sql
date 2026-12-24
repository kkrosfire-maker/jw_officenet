-- 이슈 카드 4개에 '내 상황 점검' 항목을 넣는다. SQL Editor 에 붙여넣고 Run 한 번.

update public.posts set body = '- 월 처방실적이 10만원 미만인 거래처가 몇 곳인가요?
- 그 거래처의 제약사가 제외 기준을 안내했나요?
- 제외 기준이 적용되는 시점을 확인했나요?' where src_key = 'doc261224-card1' and body = '';
update public.posts set body = '- 지금 요율만 비교하고 있지는 않나요?
- 정산에서 제외되는 기준을 확인했나요?
- 바뀐 요율이 언제부터 언제까지 적용되는지 확인했나요?' where src_key = 'doc261224-card2' and body = '';
update public.posts set body = '- 제출하는 자료가 원본 또는 원본 촬영본인가요?
- 손으로 적거나 엑셀·워드로 다시 만든 자료가 섞여 있지 않나요?
- 거래하는 제약사별 제출 기준을 확인했나요?' where src_key = 'doc261224-card3' and body = '';
update public.posts set body = '- 최근 몇 달 동안 EDI 자료가 없는 처방처가 있나요?
- 거래하는 제약사에 증빙 기간 기준이 있는지 확인했나요?
- 비어 있는 기간의 사유를 설명할 수 있나요?' where src_key = 'doc261224-card4' and body = '';

select id, title, body from public.posts where kind = 'issue' order by id;
