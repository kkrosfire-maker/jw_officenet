/* POST /api/apply  신규 딜러 문의를 Supabase inquiries 표에 저장한다(news/supabase_inquiries.sql).
 * 방문자는 넣기만 가능하고 읽기는 관리자만. 관리자 PC 는 tools_dealer_inquiry_alert 가 알려 준다.
 */
const SB_URL = 'https://mfbclctzkjdsrrsivlmg.supabase.co';
const SB_KEY = 'sb_publishable_CKV18Z4BTPr0Z5huTM3d6A_xr07oeBc'; // 공개용 키

const STATUS = ['현재 활동 중', '신규 시작'];

const readBody = (req) => new Promise((resolve) => {
  if (req.body && typeof req.body === 'object') return resolve(req.body);
  let raw = typeof req.body === 'string' ? req.body : '';
  const done = () => { try { resolve(JSON.parse(raw || '{}')); } catch (e) { resolve({}); } };
  if (raw) return done();
  req.on('data', (c) => { raw += c; if (raw.length > 10000) req.destroy(); });
  req.on('end', done);
});

module.exports = async (req, res) => {
  const reply = (code, obj) => { res.statusCode = code; res.setHeader('Content-Type', 'application/json; charset=utf-8'); res.setHeader('Cache-Control', 'no-store'); res.end(JSON.stringify(obj)); };
  if (req.method !== 'POST') return reply(405, { error: '허용되지 않는 요청입니다.' });

  // 다른 사이트에서 보내는 요청은 받지 않는다
  const origin = req.headers.origin;
  if (origin && new URL(origin).host !== req.headers.host) return reply(403, { error: '허용되지 않는 요청입니다.' });

  const b = await readBody(req);
  const line = (v, n) => String(v || '').replace(/[\r\n]+/g, ' ').trim().slice(0, n);
  const d = { name: line(b.name, 30), phone: line(b.phone, 20), email: line(b.email, 100), region: line(b.region, 50), status: line(b.status, 20),
    message: String(b.message || '').trim().slice(0, 1000) };

  if (b.website) return reply(200, { ok: true }); // 자동 입력 봇이 채우는 숨은 칸
  if (!d.name) return reply(400, { error: '이름을 입력해 주세요.' });
  if (!/^[0-9+\- ]{9,20}$/.test(d.phone) || d.phone.replace(/\D/g, '').length < 9) return reply(400, { error: '연락처를 확인해 주세요.' });
  if (d.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(d.email)) return reply(400, { error: '이메일 주소를 확인해 주세요.' });
  if (!STATUS.includes(d.status)) return reply(400, { error: '활동 상태를 선택해 주세요.' });
  if (b.agree !== true) return reply(400, { error: '개인정보 수집·이용에 동의해 주세요.' });

  try {
    const r = await fetch(SB_URL + '/rest/v1/inquiries', {
      method: 'POST', headers: { apikey: SB_KEY, Authorization: 'Bearer ' + SB_KEY, 'Content-Type': 'application/json', Prefer: 'return=minimal' },
      body: JSON.stringify(d), signal: AbortSignal.timeout(8000),
    });
    if (!r.ok) throw new Error('supabase ' + r.status);
  } catch (e) {
    console.error('apply: 저장 실패', e.message);
    return reply(503, { error: '지금은 신청서를 받을 수 없습니다. 위의 전화나 카카오톡으로 연락해 주세요.' });
  }
  reply(200, { ok: true });
};
