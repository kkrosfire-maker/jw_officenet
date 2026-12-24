-- 신규 딜러 문의 저장. 방문자는 넣기만 가능하고, 읽기·수정·삭제는 관리자만.
-- __ALERT_TOKEN__ 은 PC 알림 프로그램의 확인용 값이다. 이 저장소는 공개라서 실제 값은 파일에 적지 않는다.

create table if not exists public.inquiries (
  id         bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  name       text not null check (char_length(name) between 1 and 30),
  phone      text not null check (char_length(phone) between 9 and 20),
  status     text not null check (status in ('현재 활동 중','신규 시작')),
  region     text not null default '' check (char_length(region) <= 50),
  message    text not null default '' check (char_length(message) <= 1000),
  checked    boolean not null default false
);
alter table public.inquiries add column if not exists email text not null default '' check (char_length(email) <= 100);
alter table public.inquiries enable row level security;
revoke all on public.inquiries from anon, authenticated;
grant insert on public.inquiries to anon, authenticated;
grant select, update, delete on public.inquiries to authenticated;

drop policy if exists "방문자: 문의 넣기" on public.inquiries;
create policy "방문자: 문의 넣기" on public.inquiries for insert to anon, authenticated with check (checked = false);
drop policy if exists "관리자: 문의 읽기" on public.inquiries;
create policy "관리자: 문의 읽기" on public.inquiries for select to authenticated using (public.is_admin());
drop policy if exists "관리자: 문의 수정" on public.inquiries;
create policy "관리자: 문의 수정" on public.inquiries for update to authenticated using (public.is_admin()) with check (public.is_admin());
drop policy if exists "관리자: 문의 삭제" on public.inquiries;
create policy "관리자: 문의 삭제" on public.inquiries for delete to authenticated using (public.is_admin());

-- PC 알림용: 확인 안 한 문의의 '건수와 마지막 번호'만 돌려준다(개인정보 없음)
create or replace function public.inquiry_pending(token text) returns json
  language sql stable security definer set search_path = public
  as $$ select case when token = '__ALERT_TOKEN__'
          then (select json_build_object('count', count(*), 'last', coalesce(max(id), 0)) from public.inquiries where not checked) end $$;
grant execute on function public.inquiry_pending(text) to anon;
