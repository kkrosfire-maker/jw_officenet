"use strict";
const $ = (s, el = document) => el.querySelector(s);
const view = $("#view");
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
let suggest = {};
let dirty = false;

function toast(msg, bad) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = bad ? "bad" : "";
  t.hidden = false;
  clearTimeout(t.timer);
  t.timer = setTimeout(() => (t.hidden = true), bad ? 6000 : 2500);
}

async function api(url, method = "GET", body) {
  const opt = { method, headers: {} };
  if (body instanceof FormData) opt.body = body;
  else if (body) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  let res;
  try { res = await fetch(url, opt); }
  catch { toast("서버에 연결할 수 없습니다. 노트북과 와이파이를 확인해 주세요. 입력한 내용은 화면에 남아 있습니다.", true); throw new Error("offline"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    toast(data.error || "오류가 발생했습니다.", true);
    if (res.status === 401) showLogin(true);
    throw new Error(data.error);
  }
  return data;
}

/* ── 공통 입력 도우미 ── */
const field = (name, label, value = "", extra = "", cls = "") =>
  `<div class="${cls}"><label for="f-${name}">${label}</label><input id="f-${name}" name="${name}" value="${esc(value)}" autocomplete="off" ${extra}></div>`;
const area = (name, label, value = "") =>
  `<div class="wide"><label for="f-${name}">${label}</label><textarea id="f-${name}" name="${name}">${esc(value)}</textarea></div>`;
/* 한 줄 칸. 줄바꿈이 있는 내용은 그만큼만 늘어난다 */
const lineArea = (name, label, value = "") =>
  `<div class="wide"><label for="f-${name}">${label}</label><textarea id="f-${name}" name="${name}" rows="1" class="one">${esc(value)}</textarea></div>`;
const choice = (name, label, value, options, extra = "") =>
  `<div><label for="f-${name}">${label}</label><select id="f-${name}" name="${name}" ${extra}>${options.map(([v, t]) => `<option value="${v}" ${v === value ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
const check = (name, label, on) => `<label><input type="checkbox" name="${name}" value="1" ${on ? "checked" : ""}>${label}</label>`;
const datalists = () => Object.entries(suggest).map(([k, list]) => `<datalist id="dl-${k}">${list.map(v => `<option value="${esc(v)}">`).join("")}</datalist>`).join("");
const formData = form => Object.fromEntries(new FormData(form));

function age(p) {
  if (!p.birth) return p.age || "";
  const [y, m, d] = p.birth.split("-").map(Number), n = new Date();
  return n.getFullYear() - y - (n.getMonth() + 1 < m || (n.getMonth() + 1 === m && n.getDate() < d) ? 1 : 0);
}

/* 저장 버튼 두 번 눌림 방지 + Enter 로 실수 저장 방지 */
function onSubmit(form, handler) {
  form.addEventListener("input", () => (dirty = true));
  form.addEventListener("keydown", e => { if (e.key === "Enter" && e.target.tagName === "INPUT") e.preventDefault(); });
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const buttons = [...form.querySelectorAll("button[type=submit]")];
    if (buttons[0].disabled) return;
    buttons.forEach(b => (b.disabled = true));
    try { await handler(formData(form), e.submitter?.value); }
    catch { /* 안내는 api() 에서 */ }
    finally { buttons.forEach(b => (b.disabled = false)); }
  });
}

/* ── 로그인 ── */
let stateInfo = {};
function showInfo(s) {
  $("#ver").textContent = "v" + s.version;
  $("#addr").textContent = s.test ? "테스트 모드 (이 PC 전용)" : s.address ? "접속 주소 " + s.address : "와이파이 연결 없음";
  $("#logout").hidden = s.test;
}
async function showLogin(expired) {
  stateInfo = await (await fetch("/api/state")).json();
  showInfo(stateInfo);
  $("#nav").hidden = true;
  const setup = !stateInfo.ready;
  if (setup && !stateInfo.local) { view.innerHTML = `<div class="card login">서버 노트북에서 먼저 접속 비밀번호를 설정해 주세요.</div>`; return; }
  view.innerHTML = `<form class="card login"><h2>${setup ? "접속 비밀번호 만들기" : "비밀번호 입력"}</h2>
    <p class="muted">${setup ? "모든 기기가 함께 쓰는 비밀번호입니다. 4자 이상." : expired ? "다시 로그인해 주세요." : ""}</p>
    <label for="pw">비밀번호</label><input id="pw" type="password" required>
    <div class="row"><button class="btn main">${setup ? "만들기" : "들어가기"}</button></div></form>`;
  $("form", view).onsubmit = async e => {
    e.preventDefault();
    await api(setup ? "/api/setup" : "/api/login", "POST", { password: $("#pw").value });
    stateInfo.login = true;
    $("#nav").hidden = false;
    route();
  };
  $("#pw").focus();
}

/* ── 봉사 목록 (2026.01.10 장봉도) 별 환자·진료 나열 ── */
const outingName = o => o.date.replaceAll("-", ".") + " " + o.region;
const rxNames = v => v.rx.map(r => r.drug).join(", ");
const filter = { q: "", year: "", month: "", region: "" };  // 화면을 오가도 유지
const closed = new Set();
const opened = new Set();  // 진료 여러 건을 펼쳐 둔 환자 (목록/환자)
let listHash = "#/", showOuting = 0;  // 마지막으로 본 목록 화면, 돌아가서 보여줄 봉사 목록

function backToList(oid) {
  Object.assign(filter, { q: "", year: "", month: "", region: "" });
  closed.delete(+oid);
  showOuting = +oid;
  dirty = false;
  location.hash = listHash;
}

/* 성명 칸은 한글 6글자 폭(괄호·빈칸은 0.35, 영문은 0.6글자로 셈). 넘으면 글자를 80% 로 줄이고 두 줄까지 쓴다 */
const nameLength = name => [...name].reduce((n, c) => n + (/[ ().,'-]/.test(c) ? 0.35 : /[\u0000-\u00ff]/.test(c) ? 0.6 : 1), 0);
const nameCell = name => `<td class="name${nameLength(name) > 6.3 ? " long-name" : ""}"><b>${esc(name)}</b></td>`;

async function listsPage(mode) {
  const isVisits = mode === "visits";
  listHash = isVisits ? "#/visits" : "#/";
  /* 진료목록은 검사 열을 채울 검사결과도 함께 받는다 */
  const load = () => Promise.all([api("/api/lists"), isVisits ? api("/api/exams") : []]).then(([d, exams]) => ({ ...d, exams }));
  let data = await load();
  let byId = Object.fromEntries(data.patients.map(p => [p.id, p]));
  const uniq = list => [...new Set(list)];
  const options = (key, all, list, text = x => x) => {
    if (!list.includes(filter[key])) filter[key] = "";
    return `<select id="s-${key}" aria-label="${all}"><option value="">${all}</option>${list.map(x => `<option value="${esc(x)}" ${x === filter[key] ? "selected" : ""}>${esc(text(x))}</option>`).join("")}</select>`;
  };
  view.innerHTML = `<div class="card">
      <div class="searchbar"><input id="q" value="${esc(filter.q)}" placeholder="성명, No., ${isVisits ? "진료일, 진료과, 주호소, 진단, 처방, 검사" : "연락처, 생년월일"} 검색" aria-label="검색"></div>
      <div class="filters">${options("year", "전체 연도", uniq(data.outings.map(o => o.date.slice(0, 4))), y => y + "년")}
        ${options("month", "전체 월", uniq(data.outings.map(o => o.date.slice(5, 7))).sort(), m => +m + "월")}
        ${options("region", "전체 지역", uniq(data.outings.map(o => o.region)).sort())}
        ${isVisits ? "" : `<span class="spacer"></span><button type="button" class="btn main" id="mk">+ 새 지역 추가</button>`}</div>
      ${isVisits ? "" : `<form id="mkform" hidden><div class="grid">${field("date", "방문 날짜 (연·월·일)", today(), 'type="date" required')}${field("region", "지역명", "", 'list="dl-region" required placeholder="예: 장봉도"')}</div>
        <div class="row"><button class="btn main" type="submit">목록 만들기</button><button class="btn" type="button" id="mkno">닫기</button></div>
        <datalist id="dl-region">${uniq(data.outings.map(o => o.region)).map(r => `<option value="${esc(r)}">`).join("")}</datalist></form>`}
    </div><div id="groups"></div>`;

  const hit = (...values) => values.join(" ").toLowerCase().includes(filter.q.trim().toLowerCase());
  const patientHit = p => hit(p.name, p.phone, p.birth) || p.chart_no === filter.q.trim();
  const who = (p, oid) => `<tr class="link" tabindex="0" data-href="#/p/${p.id}${oid ? "/" + oid : ""}">`;

  /* 이전에 온 적(앞선 날짜의 봉사 목록 또는 앞선 진료)이 있으면 재진 */
  const dateOf = Object.fromEntries(data.outings.map(x => [x.id, x.date]));
  const kind = again => `<td><span class="kind ${again ? "again" : ""}">${again ? "재진" : "초진"}</span></td>`;
  const cameBefore = (p, date) => p.outings.some(i => dateOf[i] < date) || data.visits.some(v => v.patient_id === p.id && v.visit_date < date);
  const patientAgain = (p, o, mine) => o ? cameBefore(p, o.date) : mine.length > 1;
  const visitAgain = (p, v) => cameBefore(p, v.visit_date);

  /* 한 사람이 같은 날 여러 과를 보면 한 줄만 보이고 ▼ 로 펼친다 */
  const keyOf = (p, o) => `${o?.id || 0}/${p.id}`;
  const more = (p, o, n) => {
    if (n < 2) return "";
    const open = opened.has(keyOf(p, o));
    return `<button type="button" class="btn small more" data-more="${keyOf(p, o)}" aria-expanded="${open}" title="${open ? "접기" : "모두 보기"}">${n}건 ${open ? "▲" : "▼"}</button>`;
  };

  const patientRows = (people, visits, o) => people.filter(patientHit).map(p => {
    const mine = visits.filter(v => v.patient_id === p.id);
    const lines = mine.map(v => `<div>${esc([v.dept && `[${v.dept}]`, v.imp || v.cc, rxNames(v)].filter(Boolean).join(" · ") || "진료 기록 있음")}</div>`);
    const text = lines.length && `<div class="fold"><div>${(opened.has(keyOf(p, o)) ? lines : lines.slice(0, 1)).join("")}</div>${more(p, o, lines.length)}</div>`;
    const none = `<span class="muted">진료 기록 없음</span>${o ? ` <button type="button" class="btn small" data-out="${o.id}/${p.id}">목록에서 빼기</button>` : ""}`;
    return `${who(p, o?.id)}<td>${esc(p.chart_no)}</td>${nameCell(p.name)}${kind(patientAgain(p, o, mine))}<td>${esc(p.sex)}</td><td>${esc(age(p))}</td><td class="wrap">${esc(p.nationality)}</td><td class="long">${text || none}</td></tr>`;
  });
  /* 등록만 하고 아직 진료 전인 환자를 맨 위에, 그 아래 최근 진료일부터 */
  const waitingRows = (people, visits, o) => people.filter(p => patientHit(p) && !visits.some(v => v.patient_id === p.id)).map(p =>
    `${who(p, o?.id)}<td class="muted">진료 전</td><td>${esc(p.chart_no)}</td>${nameCell(p.name)}${kind(patientAgain(p, o, []))}<td>${esc(p.sex)}</td><td>${esc(age(p))}</td><td colspan="5"></td><td class="long wrap">${esc(o ? testsOf(p.id, o.date) : "")}</td><td></td></tr>`);
  /* 그 날 받은 검사 종류 (X-ray, 초음파 …) */
  const testsOf = (pid, date) => EXAM_KINDS.filter(k => data.exams.some(x => x.patient_id === pid && x.exam_date === date && x.kind === k)).join(", ");
  const testCell = text => `<td class="long wrap">${esc(text)}</td>`;
  const visitRows = (people, visits, o) => {
    const byPatient = new Map();
    visits.filter(v => patientHit(byId[v.patient_id]) || hit(v.visit_date, v.dept, v.cc, v.imp, v.treatment, v.place, rxNames(v), testsOf(v.patient_id, v.visit_date)))
      .forEach(v => byPatient.set(v.patient_id, [...(byPatient.get(v.patient_id) || []), v]));
    const cells = v => `<td>${esc(v.dept)}</td><td class="long">${esc(v.cc)}</td><td class="long">${esc(v.imp)}</td><td class="long">${esc(v.treatment)}</td><td class="long">${esc(rxNames(v))}</td>`;
    const rows = [...byPatient].map(([pid, mine]) => {
      const p = byId[pid], [v, ...rest] = mine;
      return `${who(p, o?.id)}<td>${esc(v.visit_date)}</td><td>${esc(p.chart_no)}</td>${nameCell(p.name)}${kind(visitAgain(p, v))}<td>${esc(p.sex)}</td><td>${esc(age(p))}</td>${cells(v)}${testCell(testsOf(pid, v.visit_date))}<td class="end">${more(p, o, mine.length)}</td></tr>`
        + (opened.has(keyOf(p, o)) ? rest.map((x, i) => `${who(p, o?.id).replace('class="link"', 'class="link sub"')}<td>${x.visit_date === v.visit_date ? "" : esc(x.visit_date)}</td><td colspan="5"></td>${cells(x)}${testCell(x.visit_date === mine[i].visit_date ? "" : testsOf(pid, x.visit_date))}<td></td></tr>`).join("") : "");
    });
    return waitingRows(people, visits, o).concat(rows);
  };
  const heads = isVisits ? ["진료일", "No.", "성명", "초/재진", "성별", "나이", "진료과", "주호소", "진단", "처치", "처방", "검사", ""] : ["No.", "성명", "초/재진", "성별", "나이", "국적", "진료 내용"];

  /* 열 너비를 고정해 모든 목록의 칸 위치를 맞춘다. 0 은 남는 폭 */
  const widths = isVisits ? [98, 44, 110, 58, 36, 36, 92, 0, 0, 0, 0, 112, 76] : [44, 110, 58, 36, 36, 80, 0];

  const group = (o, people, visits) => {
    const rows = (isVisits ? visitRows : patientRows)(people, visits, o);
    if (filter.q.trim() && !rows.length) return "";
    const key = o ? o.id : 0;
    return `<details class="card group" data-key="${key}" ${closed.has(key) && !filter.q.trim() ? "" : "open"}>
      <summary><b>${o ? esc(outingName(o)) : "봉사 목록 없음"}</b> <span class="muted">환자 ${people.length}명 · 진료 ${visits.length}건</span></summary>
      ${isVisits ? "" : o ? `<div class="row"><a class="btn small" href="#/new/${o.id}">+ 이 목록에 환자 등록</a><a class="btn small" href="#/load/${o.id}">기존 주민 불러오기</a>${people.length ? "" : `<button type="button" class="btn small danger" data-del="${o.id}">빈 목록 삭제</button>`}</div>`
          : `<p class="muted">환자를 열어 인적사항에 지역을 입력하면 해당 봉사 목록으로 들어갑니다.</p>`}
      ${rows.length ? `<div class="scroll"><table class="list ${isVisits ? "visits" : "patients"}"><colgroup>${widths.map(w => `<col${w ? ` style="width:${w}px"` : ""}>`).join("")}</colgroup><thead><tr>${heads.map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>` : `<p class="muted">환자가 없습니다.</p>`}</details>`;
  };
  const draw = () => {
    const shown = data.outings.filter(o => (!filter.year || o.date.startsWith(filter.year)) && (!filter.month || o.date.slice(5, 7) === filter.month) && (!filter.region || o.region === filter.region));
    let html = shown.map(o => group(o, data.patients.filter(p => p.outings.includes(o.id)), data.visits.filter(v => v.outing_id === o.id))).join("");
    const rest = data.patients.filter(p => !p.outings.length);
    if (rest.length && !filter.year && !filter.month && !filter.region) html += group(null, rest, data.visits.filter(v => !v.outing_id));
    $("#groups").innerHTML = html || `<div class="card muted">${data.outings.length ? "검색 결과가 없습니다." : `봉사 목록이 없습니다. <a href="#/">환자목록</a>의 '새 지역 추가'로 먼저 만들어 주세요.`}</div>`;
    view.querySelectorAll("details.group").forEach(d => (d.ontoggle = () => { if (!filter.q.trim()) closed[d.open ? "delete" : "add"](+d.dataset.key); }));
  };

  $("#q").oninput = e => { filter.q = e.target.value; draw(); };
  ["year", "month", "region"].forEach(k => ($("#s-" + k).onchange = e => { filter[k] = e.target.value; draw(); }));
  if (!isVisits) {
    $("#mk").onclick = () => { $("#mkform").hidden = false; $("#f-region").focus(); };
    $("#mkno").onclick = () => ($("#mkform").hidden = true);
    $("#mkform").onsubmit = async e => {
      e.preventDefault();
      const made = formData(e.target);
      const { id } = await api("/api/outings", "POST", made);
      toast(outingName(made) + " 목록을 만들었습니다.");
      backToList(id);
      route();  // 같은 화면이라 주소가 바뀌지 않으므로 직접 다시 그린다
    };
  }
  const groups = $("#groups");
  groups.onclick = async e => {
    const fold = e.target.closest("[data-more]");
    if (fold) {
      const key = fold.dataset.more;
      opened[opened.has(key) ? "delete" : "add"](key);
      draw();
      return $(`[data-more="${key}"]`, groups)?.focus();
    }
    const out = e.target.closest("[data-out]"), del = e.target.closest("[data-del]"), tr = e.target.closest("[data-href]");
    if (out) { await api(`/api/outings/${out.dataset.out.replace("/", "/patients/")}`, "DELETE"); listsPage(mode); }
    else if (del) { await api("/api/outings/" + del.dataset.del, "DELETE"); listsPage(mode); }
    else if (tr) location.hash = tr.dataset.href;
  };
  groups.onkeydown = e => { if (e.key === "Enter" && e.target.matches("[data-href]")) location.hash = e.target.dataset.href; };
  draw();
  $("#q").focus();

  /* 진료목록은 켜 두면 다른 화면·기기에서 입력한 내용이 자동으로 나타난다 */
  if (isVisits) {
    let before = JSON.stringify(data);
    const timer = setInterval(async () => {
      if (!groups.isConnected) return clearInterval(timer);
      const res = await Promise.all(["/api/lists", "/api/exams"].map(u => fetch(u))).catch(() => null);
      if (!res?.every(r => r.ok)) return;
      const [lists, exams] = await Promise.all(res.map(r => r.json()));
      const fresh = { ...lists, exams }, text = JSON.stringify(fresh);
      if (text === before || !groups.isConnected) return;
      before = text;
      if (JSON.stringify(fresh.outings) !== JSON.stringify(data.outings)) return listsPage(mode);  // 새 지역이 생기면 고르는 칸까지 다시
      data = fresh;
      byId = Object.fromEntries(data.patients.map(p => [p.id, p]));
      draw();
    }, 3000);
  }
}

/* ── 같은 지역의 기존 주민을 이번 목록으로 불러오기 (No. 그대로) ── */
async function joinOuting(oid, pid) {
  await api(`/api/outings/${oid}/patients/${pid}`, "POST");
  toast("목록에 올렸습니다.");
  backToList(oid);
}

async function loadPage(oid) {
  const data = await api("/api/lists"), o = data.outings.find(x => x.id === oid);
  if (!o) { location.hash = "#/"; return; }
  const people = data.patients.filter(p => p.region === o.region && !p.outings.includes(oid));
  const lastOf = {};
  data.visits.forEach(v => (lastOf[v.patient_id] ??= v));  // 최근 진료일 순으로 오므로 첫 건이 마지막 진료
  view.innerHTML = `<div class="card"><h2>${esc(outingName(o))} · 기존 주민 불러오기</h2>
    <p class="muted">누르면 이 목록에 올라갑니다. No.는 그대로입니다.</p>
    <input id="q" placeholder="성명, No., 생년월일로 검색" aria-label="주민 검색"></div>
    <div class="card scroll"><table><thead><tr><th>No.</th><th>성명</th><th>성별</th><th>나이</th><th>생년월일</th><th>마지막 진료</th></tr></thead><tbody></tbody></table><p class="muted" id="empty">불러올 주민이 없습니다.</p></div>`;
  const draw = () => {
    const q = $("#q").value.trim();
    const rows = people.filter(p => !q || p.chart_no === q || (p.name + " " + p.birth).includes(q));
    $("tbody", view).innerHTML = rows.map(p => `<tr class="link" tabindex="0" data-id="${p.id}"><td>${esc(p.chart_no)}</td><td><b>${esc(p.name)}</b></td><td>${esc(p.sex)}</td><td>${esc(age(p))}</td><td>${esc(p.birth)}</td><td>${lastOf[p.id] ? esc(visitTitle(lastOf[p.id])) : `<span class="muted">기록 없음</span>`}</td></tr>`).join("");
    $("#empty").hidden = rows.length > 0;
  };
  const pick = e => { const tr = e.target.closest("tr[data-id]"); if (tr && (e.type === "click" || e.key === "Enter")) joinOuting(oid, tr.dataset.id); };
  $("tbody", view).onclick = pick;
  $("tbody", view).onkeydown = pick;
  $("#q").oninput = draw;
  draw();
  $("#q").focus();
}

/* ── 환자 인적사항 ── */
const HOME = "대한민국", CUSTOM = "__custom";

function nationalityField(p) {
  const value = p.id ? p.nationality : HOME;  // 새 환자만 대한민국이 기본
  const list = [...new Set([HOME, ...(suggest.nationality || []), value].filter(Boolean))];
  const options = [...(value ? [] : [["", "-"]]), ...list.map(n => [n, n]), [CUSTOM, "직접 입력…"]];
  return `<div><label for="f-nationality">국적</label><select id="f-nationality" name="nationality">${options.map(([v, t]) => `<option value="${esc(v)}" ${v === value ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
    <input id="f-nationality_custom" name="nationality_custom" placeholder="국적 직접 입력" aria-label="국적 직접 입력" autocomplete="off" hidden></div>`;
}

const yesNo = (name, label, p) =>
  choice(name, label, p.id ? p[name] : "N", [...(p.id && !p[name] ? [["", "-"]] : []), ["N", "No"], ["Y", "Yes"]]);
const naField = (name, label, p) => field(name, label, p[name] || "N/A", "data-na");

function bindPatientForm(form) {
  const birth = $("#f-birth", form);
  birth.addEventListener("change", () => {
    const d = birth.value.trim().replace(/[./\s]+/g, "-").match(/^(\d{4})-?(\d{1,2})-?(\d{1,2})-?$/);
    if (d) $("#f-age", form).value = age({ birth: d.slice(1).join("-") });
  });
  const select = $("#f-nationality", form), custom = $("#f-nationality_custom", form);
  select.addEventListener("change", () => {
    custom.hidden = select.value !== CUSTOM;
    custom.required = !custom.hidden;
    if (!custom.hidden) custom.focus();
  });
  /* N/A 칸은 누르면 전체 선택 → 바로 쳐서 덮어쓰고, 비우고 나가면 N/A 로 되돌림 */
  form.querySelectorAll("[data-na]").forEach(i => {
    i.addEventListener("focus", () => setTimeout(() => i.value === "N/A" && i.select()));
    i.addEventListener("blur", () => (i.value = i.value.trim() || "N/A"));
  });
}

function patientData(data) {
  if (data.nationality === CUSTOM) data.nationality = data.nationality_custom.trim();
  delete data.nationality_custom;
  return data;
}

function patientForm(p, outings, oid) {
  const must = name => !p.id || p[name] ? "required" : "";  // 예전 자료의 빈칸 때문에 수정이 막히지 않게
  return `<form id="pform">
  <h3>인적사항</h3><div class="grid">
    ${p.id ? field("region", "지역", p.region, 'list="dl-region"') : choice("outing_id", "봉사 목록 *", oid || outings[0].id, outings.map(o => [o.id, esc(outingName(o))]))}
    ${field("chart_no", "No. (비우면 지역별 자동)", p.chart_no)}${field("name", "성명 *", p.name, "required")}
    ${nationalityField(p)}
    ${choice("sex", "성별 *", p.sex || "", [["", "-"], ["M", "남 (M)"], ["F", "여 (F)"]], must("sex"))}
    ${field("birth", "생년월일 * (예: 19800305)", p.birth, 'inputmode="numeric" ' + must("birth"))}
    ${field("age", "나이 * (자동 계산)", age(p), 'inputmode="numeric" ' + must("age"))}
    ${field("job", "직업", p.job)}${field("phone", "연락처 *", p.phone, 'inputmode="tel" ' + must("phone"))}
    ${p.id ? field("address", "주소", p.address, "", "wide") : `<div class="wide withbtn">${field("address", "주소")}<button type="button" class="btn" id="lookup">정보확인</button></div>`}
  </div>${p.id ? "" : `<div id="found" hidden></div>`}
  <h3>과거력·가족력 (P/H &amp; F/H)</h3>
  <div class="checks">${check("dm", "당뇨 D.M", p.dm)}${check("htn", "고혈압 HTN", p.htn)}${check("al_atopy", "아토피", p.al_atopy)}${check("al_asthma", "천식", p.al_asthma)}${check("al_rhinitis", "비염", p.al_rhinitis)}</div>
  <div class="grid">
    ${naField("ca_hx", "암 병력 Ca.Hx", p)}${naField("al_drug", "약 알레르기", p)}${naField("al_food", "음식 알레르기", p)}${naField("al_others", "기타", p)}
    ${yesNo("smoking", "흡연", p)}${field("smoking_amt", "개비/일", p.smoking_amt)}
    ${yesNo("alcohol", "음주", p)}${field("alcohol_freq", "회/주", p.alcohol_freq)}${field("alcohol_amt", "1회 소주(병)", p.alcohol_amt)}
    ${area("history", "메모", p.history)}
  </div>
  <div class="row"><button class="btn main" type="submit">${p.id ? "인적사항 저장" : "등록"}</button></div>
  </form>`;
}

async function newPatientPage(oid) {
  const { outings } = await api("/api/lists");
  if (!outings.length) {
    view.innerHTML = `<div class="card"><h2>환자 등록</h2><p>봉사 목록이 없습니다. <a href="#/">환자목록</a>의 '새 지역 추가'로 먼저 만들어 주세요.</p></div>`;
    return;
  }
  view.innerHTML = `<div class="card"><h2>환자 등록</h2><p class="muted" id="dup"></p>${patientForm({}, outings, oid)}</div>${datalists()}`;
  const name = $("#f-name"), select = $("#f-outing_id"), phone = $("#f-phone"), box = $("#found");
  const digits = t => t.replace(/\D/g, "");
  /* 성명(일부 포함) 또는 연락처가 같은 기존 환자 */
  const findSame = async () => {
    const n = name.value.trim(), t = phone.value.trim(), q = x => api("/api/patients?q=" + encodeURIComponent(x));
    const rows = [...(n.length > 1 ? (await q(n)).filter(p => p.name.includes(n)) : []), ...(digits(t).length > 7 ? (await q(t)).filter(p => digits(p.phone) === digits(t)) : [])];
    return [...new Map(rows.map(p => [p.id, p])).values()].sort((a, b) => (b.name === n) - (a.name === n));
  };
  name.onchange = async () => {
    const n = (await findSame()).length;
    $("#dup").textContent = n ? `비슷한 기존 환자가 ${n}명 있습니다. 주소 옆 '정보확인'을 눌러 확인해 주세요.` : "";
  };
  const lookup = async () => {
    if (name.value.trim().length < 2 && digits(phone.value).length < 8) return toast("성명(2자 이상)이나 연락처를 먼저 입력해 주세요.", true);
    const outing = outings.find(o => o.id === +select.value);
    const all = await findSame();
    const people = await Promise.all(all.slice(0, 10).map(p => api("/api/patients/" + p.id)));
    box.hidden = false;
    box.innerHTML = (people.length ? `<b>기존 기록 ${all.length}명</b>${all.length > 10 ? ` <span class="muted">10명만 표시합니다. 성명을 더 정확히 입력해 주세요.</span>` : ""}` : "기존 기록이 없습니다. 처음 오신 분입니다.") + people.map(p => {
      const joined = p.outings.some(o => o.id === outing.id);
      const action = p.region !== outing.region ? `<span class="muted">다른 지역에 등록된 분</span>` : joined ? `<span class="muted">이미 이 목록에 있습니다</span>` : `<button type="button" class="btn main small" data-join="${p.id}">새로 등록하지 않고 이 목록에 올리기</button>`;
      return `<div class="person"><div class="row"><b>${esc(p.region)} No.${esc(p.chart_no)} ${esc(p.name)}</b><span class="muted">${esc([p.sex, age(p) && age(p) + "세", p.birth, p.phone].filter(Boolean).join(" · "))}</span><span class="spacer"></span>${action}</div>
        ${p.visits.length ? visitsHtml(p.visits, true) : `<p class="muted">진료 기록은 없습니다.</p>`}</div>`;
    }).join("");
  };
  $("#lookup").onclick = () => lookup().catch(() => {});
  select.onchange = () => { box.hidden = true; };
  box.onclick = e => { const b = e.target.closest("[data-join]"); if (b) joinOuting(+select.value, b.dataset.join).catch(() => {}); };
  bindPatientForm($("#pform"));
  onSubmit($("#pform"), async data => {
    await api("/api/patients", "POST", patientData(data));
    toast(`${data.name} 님을 등록했습니다.`);
    backToList(data.outing_id);
  });
  name.focus();
}

/* ── 환자 상세 + 진료 입력 ── */
const rxRow = (r = {}) => `<div class="rx-row">
  <input data-k="drug" list="dl-drug" placeholder="약품명" aria-label="약품명" value="${esc(r.drug)}">
  <input data-k="dose" placeholder="1회 용량" aria-label="1회 용량" value="${esc(r.dose)}">
  <input data-k="freq" placeholder="하루 횟수" aria-label="하루 횟수" inputmode="numeric" value="${esc(r.freq)}">
  <input data-k="days" placeholder="일수" aria-label="일수" inputmode="numeric" value="${esc(r.days)}">
  <button type="button" class="btn" data-del aria-label="처방 줄 삭제">×</button></div>`;

const rxText = rx => rx.map(r => [r.drug, r.dose, r.freq && `하루 ${r.freq}회`, r.days && `${r.days}일`].filter(Boolean).join(" ")).join(" / ");

const visitTitle = v => v.visit_date + (v.dept ? `[${v.dept}]` : "");

const VITALS = [["bp", "BP"], ["pulse", "Pulse"], ["temp", "Temp"], ["weight", "Wt"], ["glucose", "Glu"]];
const vitalText = v => VITALS.filter(([k]) => v[k]).map(([k, t]) => `${t} ${v[k]}`).join(" · ");

/* 지난 진료: 날짜는 한 번만, 그 아래 진료과마다 한 줄. 최근 날짜부터, 같은 날은 입력한 순서대로 */
function visitsHtml(visits, readOnly, exams) {
  const days = new Map();
  visits.forEach(v => days.set(v.visit_date, [...(days.get(v.visit_date) || []), v]));
  const body = [...days].reverse().map(([date, list]) => {
    /* 활력징후가 같으면 한 번만, 과마다 다르면 과 이름을 붙여 모두 보여준다 */
    const vitals = new Map();
    list.forEach(v => { const t = vitalText(v); if (t && !vitals.has(t)) vitals.set(t, v.dept); });
    const vital = [...vitals].map(([t, dept]) => (vitals.size > 1 && dept ? `[${dept}] ` : "") + t).join(" / ");
    const place = [...new Set(list.map(v => v.place).filter(Boolean))].join(", ");
    const tests = (exams || []).filter(x => x.exam_date === date).length;
    return `<tbody><tr class="day"><td colspan="${readOnly ? 6 : 7}"><div class="fold"><div><b>${esc(date)}</b> <span class="muted">${esc(place)}</span> <span class="vital">${esc(vital)}</span></div>
      ${readOnly ? "" : `<button type="button" class="btn small exam ${tests ? "has" : ""}" data-exams="${date}">검사내용${tests ? " " + tests : ""}</button>`}</div></td></tr>
      ${list.map(v => `<tr><td><b>${esc(v.dept || "-")}</b>${v.writer ? `<div class="muted">${esc(v.writer)}</div>` : ""}</td>${[v.cc, v.pi, v.imp, v.treatment].map(x => `<td>${esc(x)}</td>`).join("")}<td>${v.rx.map(r => `<div>${esc(rxText([r]))}</div>`).join("")}</td>${readOnly ? "" : `<td><button type="button" class="btn small" data-edit="${v.id}">수정</button></td>`}</tr>`).join("")}</tbody>`;
  }).join("");
  return `<div class="scroll"><table class="history"><colgroup><col style="width:100px"><col><col><col style="width:14%"><col><col style="width:22%">${readOnly ? "" : `<col style="width:74px">`}</colgroup>
    <thead><tr>${["진료과", "C/C", "P/I", "Imp.", "경과·처치", "처방", ...(readOnly ? [] : [""])].map(h => `<th>${h}</th>`).join("")}</tr></thead>${body}</table></div>`;
}

function visitForm(v) {
  return `<form id="vform">
  <div class="grid">
    ${field("visit_date", "진료일", v.visit_date, 'type="date" required')}
    ${field("place", "진료장소", v.place, 'list="dl-place"')}
    ${field("dept", "진료과", v.dept, 'list="dl-dept" placeholder="예: 내과"')}
    ${field("writer", "기록자", v.writer, 'list="dl-writer"')}
  </div><p class="muted" id="where"></p>
  <h3>활력징후 <span class="muted" id="vfrom"></span></h3><div class="grid">
    ${field("bp", "혈압 (mmHg)", v.bp, 'placeholder="120/80"')}${field("pulse", "맥박 (회/분)", v.pulse, 'inputmode="numeric"')}
    ${field("temp", "체온 (℃)", v.temp, 'inputmode="decimal"')}${field("weight", "체중 (kg)", v.weight, 'inputmode="decimal"')}${field("glucose", "혈당", v.glucose)}
  </div>
  <h3>진료 내용</h3><div class="grid">
    ${lineArea("cc", "C/C (주호소)", v.cc)}${lineArea("pi", "P/I (현병력)", v.pi)}
    ${field("imp", "Imp. (진단)", v.imp, 'list="dl-imp"', "wide")}
    ${lineArea("treatment", "경과 · 처치", v.treatment)}
  </div>
  <h3>처방약</h3><div id="rx">${(v.rx?.length ? v.rx : [{}]).map(rxRow).join("")}</div>
  <button type="button" class="btn" id="addrx">+ 약 추가</button>
  <div class="row">
    <button class="btn main" type="submit" value="stay">저장</button>
    <button class="btn" type="submit" value="next">저장하고 다음 환자</button>
    ${v.id ? `<span class="spacer"></span><button type="button" class="btn" id="cancel">취소</button><button type="button" class="btn danger" id="delv">이 진료 삭제</button>` : ""}
  </div></form>`;
}

async function patientPage(id, oid) {
  const [p, s] = await Promise.all([api("/api/patients/" + id), api("/api/suggest")]);
  suggest = s;
  const has = v => v && v.toUpperCase() !== "N/A";
  const tags = [p.dm && "당뇨", p.htn && "고혈압", has(p.ca_hx) && "암: " + p.ca_hx, has(p.al_drug) && "약 알레르기: " + p.al_drug, has(p.al_food) && "음식 알레르기: " + p.al_food, has(p.al_others) && "기타: " + p.al_others].filter(Boolean);
  /* 지난 진료가 있거나 이전 봉사 때 온 분이면 재진. 오늘 처음 와서 진료한 분은 초진 */
  const lastVisit = p.visits[p.visits.length - 1];
  const again = p.visits.some(v => v.visit_date < today()) || new Set(p.outings.map(o => o.date)).size > 1;
  view.innerHTML = `<div class="card">
      <div class="row" style="margin:0"><h2 style="margin:0">${esc(p.region)} No.${esc(p.chart_no)} ${esc(p.name)}</h2>
      <span class="muted">${esc([p.sex, age(p) && age(p) + "세", p.nationality, p.phone].filter(Boolean).join(" · "))}</span><span class="spacer"></span>
      <a class="btn main" href="/print/${p.id}" target="_blank">진료기록부 인쇄</a><a class="btn" href="/word/${p.id}">워드 받기</a></div>
      <div>${tags.map(t => `<span class="tag">${esc(t)}</span>`).join("")}</div>
      <p class="lastvisit"><span class="kind ${again ? "again" : ""}">${again ? "재진" : "초진"}</span> ${lastVisit ? `마지막 진료 <b>${esc(visitTitle(lastVisit))}</b>` : "지난 진료 기록 없음"}</p>
      <details><summary class="btn">인적사항·과거력 보기/수정</summary>${patientForm(p)}
        <div class="row"><span class="spacer"></span><button type="button" class="btn danger" id="delp">환자 삭제</button></div></details>
    </div>
    <details class="card" id="vbox"><summary class="btn main"></summary><div></div></details>
    <div class="card"><div class="row" style="margin:0 0 12px"><h2 style="margin:0">지난 진료 ${p.visits.length}건</h2>
      <button type="button" class="btn small exam ${p.exams.length ? "has" : ""}" data-exams="">지난검사보기${p.exams.length ? " " + p.exams.length : ""}</button></div>${p.visits.length ? visitsHtml(p.visits, false, p.exams) : `<p class="muted">아직 진료 기록이 없습니다.</p>`}</div>
    ${datalists()}`;

  bindPatientForm($("#pform"));
  onSubmit($("#pform"), async data => {
    await api("/api/patients/" + p.id, "PUT", { ...patientData(data), version: p.version });
    toast("인적사항을 저장했습니다.");
    const pending = dirtyVisit();
    if (pending) p.version++;
    else { dirty = false; patientPage(id, oid); }
  });

  let visitDirty = false;
  const dirtyVisit = () => visitDirty;

  const showForm = v => {
    visitDirty = false;
    const box = $("#vbox");
    $("summary", box).textContent = v.id ? `${v.visit_date} 진료 수정` : "+ 새 진료 기록 입력";
    box.lastElementChild.innerHTML = visitForm(v);
    box.open = !!v.id;  // 새 진료는 접어 두고, 수정은 바로 펼친다
    const form = $("#vform");
    form.addEventListener("input", () => (visitDirty = true));
    const where = () => { const date = $("#f-visit_date").value; $("#where").textContent = p.region && date ? `'${outingName({ date, region: p.region })}' 목록에 저장됩니다.` : ""; };
    $("#f-visit_date").addEventListener("input", where);
    where();
    /* 같은 날 먼저 본 과에서 잰 활력징후를 이어받는다. 직접 고친 칸은 건드리지 않는다 */
    const filled = {};
    const carryVitals = () => {
      const sameDay = p.visits.filter(x => x.visit_date === $("#f-visit_date").value);
      VITALS.forEach(([k]) => {
        const input = $("#f-" + k);
        if (input.value !== (filled[k] || "")) return;
        input.value = filled[k] = sameDay.find(x => x[k])?.[k] || "";
      });
      $("#vfrom").textContent = VITALS.some(([k]) => filled[k] && $("#f-" + k).value === filled[k]) ? "같은 날 먼저 입력한 값을 가져왔습니다. 다시 쟀으면 고쳐 주세요." : "";
    };
    if (!v.id) {
      $("#f-visit_date").addEventListener("input", carryVitals);
      carryVitals();
    }
    $("#addrx").onclick = () => $("#rx").insertAdjacentHTML("beforeend", rxRow());
    $("#rx").onclick = e => { if (e.target.closest("[data-del]")) { e.target.closest(".rx-row").remove(); visitDirty = dirty = true; } };
    onSubmit(form, async (data, mode) => {
      data.rx = [...form.querySelectorAll(".rx-row")].map(row => Object.fromEntries([...row.querySelectorAll("[data-k]")].map(i => [i.dataset.k, i.value])));
      localStorage.setItem("last", JSON.stringify({ region: p.region, place: data.place, dept: data.dept, writer: data.writer, date: data.visit_date, saved: today() }));
      const url = `/api/patients/${p.id}/visits`;
      if (v.id) await api(`${url}/${v.id}`, "PUT", { ...data, version: v.version });
      else await api(url, "POST", data);
      dirty = false;
      toast("진료 기록을 저장했습니다.");
      if (mode === "next") oid ? backToList(oid) : (location.hash = listHash);
      else patientPage(id, oid);
    });
    if (v.id) {
      $("#cancel").onclick = () => { dirty = false; patientPage(id, oid); };
      $("#delv").onclick = async () => {
        if (!confirm(`${v.visit_date} 진료 기록을 삭제할까요? 되돌릴 수 없습니다.`)) return;
        await api("/api/visits/" + v.id, "DELETE");
        dirty = false;
        patientPage(id, oid);
      };
    }
  };

  /* 장소·기록자·진료일은 오늘 이 기기에서 마지막에 쓴 값을 이어받는다(종이 기록 옮겨 적기 편하게) */
  let last = JSON.parse(localStorage.getItem("last") || "{}");
  const fresh = last.saved === today();
  const outing = p.outings.find(o => o.id === oid);
  const date = outing?.date || (fresh && last.date) || today();  // 연 목록의 날짜에 맞춘다
  showForm({ visit_date: date, place: (last.region === p.region && last.place) || p.region, dept: last.dept || "", writer: last.writer || "" });
  view.querySelectorAll("[data-edit]").forEach(b => (b.onclick = () => {
    if (visitDirty && !confirm("작성 중인 진료 내용을 버릴까요?")) return;
    showForm(p.visits.find(v => v.id === +b.dataset.edit));
    $("#vbox").scrollIntoView();
  }));
  view.querySelectorAll("[data-exams]").forEach(b => (b.onclick = () => showExams(p, b.dataset.exams)));
  $("#delp").onclick = async () => {
    if (prompt(`환자와 모든 진료 기록·검사결과가 삭제됩니다. 삭제하려면 성명(${p.name})을 입력하세요.`) !== p.name) return;
    await api("/api/patients/" + p.id, "DELETE");
    dirty = false;
    location.hash = "#/";
  };
}

/* ── 검사결과 (X-ray·초음파·혈액검사) ── */
const EXAM_KINDS = ["X-ray", "초음파", "혈액검사", "기타"];
const isPdf = f => /\.pdf$/i.test(f.name);
const examHtml = x => `<div class="examitem"><span class="kind">${esc(x.kind)}</span>${x.memo ? `<p>${esc(x.memo)}</p>` : ""}
  <div class="shots">${x.files.map(f => `<a href="/exam-file/${f.id}" target="_blank" title="크게 보기">${isPdf(f) ? `<span class="pdf">PDF 열기</span>` : `<img src="/exam-file/${f.id}" alt="${esc(x.kind)} ${esc(f.name)}">`}<small>${esc(f.name)}</small></a>`).join("")}</div></div>`;

/* 보던 화면(작성 중인 진료 포함)은 그대로 두고 위에 띄운다. date 가 비면 그 환자의 모든 검사 */
function showExams(p, date) {
  const list = p.exams.filter(x => !date || x.exam_date === date), days = [...new Set(list.map(x => x.exam_date))];
  const box = document.createElement("dialog");
  box.innerHTML = `<div class="row" style="margin:0 0 10px"><h2 style="margin:0">${esc(p.region)} No.${esc(p.chart_no)} ${esc(p.name)} · ${date ? esc(date) + " 검사결과" : `지난 검사 ${list.length}건`}</h2><span class="spacer"></span>
      <a class="btn small" href="#/exams/${p.id}${date ? "/" + date : ""}">+ 검사결과 등록</a><button type="button" class="btn small" data-close>닫기</button></div>
    ${days.map(d => `<section><h3>${esc(d)}</h3>${list.filter(x => x.exam_date === d).map(examHtml).join("")}</section>`).join("") || `<p class="muted">등록된 검사결과가 없습니다.</p>`}`;
  box.onclick = e => { if (e.target === box || e.target.closest("[data-close]")) box.close(); };
  box.onclose = () => box.remove();
  view.append(box);
  box.showModal();
}

async function examsPage(pid, date) {
  const [{ patients }, exams] = await Promise.all([api("/api/lists"), api("/api/exams")]);
  const label = p => `${p.region} No.${p.chart_no} ${p.name}`;
  view.innerHTML = `<form class="card" id="xform"><h2>검사결과 등록</h2><div class="grid">
      <div><label for="x-find">환자 찾기</label><input id="x-find" placeholder="성명, No., 지역" autocomplete="off"></div>
      <div style="grid-column:span 2"><label for="x-pid">환자 *</label><select id="x-pid" required></select></div>
      ${field("exam_date", "검사일 *", date || today(), 'type="date" required')}
      ${choice("kind", "종류 *", "", [["", "-"], ...EXAM_KINDS.map(k => [k, k])], "required")}
      <div class="wide"><label for="f-files">사진·PDF (여러 개 선택 가능)</label><input id="f-files" name="files" type="file" multiple accept=".jpg,.jpeg,.png,.gif,.webp,.bmp,.pdf"></div>
      ${lineArea("memo", "결과 내용 (혈액검사 수치, 판독 소견 등)")}
    </div><div class="row"><button class="btn main" type="submit">등록</button></div></form>
    <div class="card"><h2>검사결과 ${exams.length}건</h2><input id="q" placeholder="성명, No., 지역, 검사일, 종류, 내용 검색" aria-label="검사결과 검색">
      <div class="scroll"><table><thead><tr>${["검사일", "환자", "종류", "결과 내용", "파일", ""].map(h => `<th>${h}</th>`).join("")}</tr></thead><tbody></tbody></table></div><p class="muted" id="empty">검사결과가 없습니다.</p></div>`;
  const select = $("#x-pid"), find = $("#x-find"), q = $("#q");
  const has = (text, word) => text.toLowerCase().includes(word.trim().toLowerCase());
  const fill = keep => {
    const list = patients.filter(p => has(label(p), find.value));
    select.innerHTML = `<option value="">${list.length ? "-" : "해당 환자 없음"}</option>` + list.map(p => `<option value="${p.id}">${esc(label(p))}${p.birth ? ` (${esc(p.birth)})` : ""}</option>`).join("");
    select.value = list.some(p => p.id === keep) ? keep : find.value.trim() && list.length === 1 ? list[0].id : "";
  };
  find.oninput = () => fill(+select.value);
  fill(pid);
  const draw = () => {
    const rows = exams.filter(x => has([label(x), x.exam_date, x.kind, x.memo].join(" "), q.value));
    $("tbody", view).innerHTML = rows.map(x => `<tr class="link" tabindex="0" data-id="${x.id}"><td>${esc(x.exam_date)}</td><td><b>${esc(label(x))}</b></td><td>${esc(x.kind)}</td><td class="long">${esc(x.memo)}</td><td>${x.files.length ? x.files.length + "개" : ""}</td><td class="end"><button type="button" class="btn small danger" data-delx="${x.id}">삭제</button></td></tr>`).join("");
    $("#empty").hidden = rows.length > 0;
  };
  q.oninput = draw;
  const pick = async e => {
    const del = e.target.closest("[data-delx]"), tr = e.target.closest("tr[data-id]");
    if (!tr || (e.type === "keydown" && (e.key !== "Enter" || del))) return;
    const x = exams.find(i => i.id === +tr.dataset.id);
    if (!del) return showExams({ ...x, id: x.patient_id, exams: exams.filter(i => i.patient_id === x.patient_id) }, x.exam_date);
    if (!confirm(`${label(x)} ${x.exam_date} ${x.kind} 검사결과를 삭제할까요? 되돌릴 수 없습니다.`)) return;
    await api("/api/exams/" + x.id, "DELETE");
    exams.splice(exams.indexOf(x), 1);
    $("h2", q.parentElement).textContent = `검사결과 ${exams.length}건`;
    draw();
  };
  $("tbody", view).onclick = e => pick(e).catch(() => {});
  $("tbody", view).onkeydown = e => pick(e).catch(() => {});
  draw();
  onSubmit($("#xform"), async () => {
    await api(`/api/patients/${select.value}/exams`, "POST", new FormData($("#xform")));
    toast("검사결과를 등록했습니다.");
    dirty = false;
    await examsPage(+select.value, $("#f-exam_date").value);  // 같은 환자의 다음 검사를 이어서 올리기 쉽게
  });
}

/* ── 통계 ── */
async function statsPage() {
  view.innerHTML = `<div class="card"><h2>통계</h2><div class="grid">
    ${field("start", "시작일", today().slice(0, 4) + "-01-01", 'type="date"')}${field("end", "종료일", today(), 'type="date"')}</div>
    <div class="row"><button class="btn main" id="go">조회</button><button class="btn" id="xls">이 기간 엑셀 내보내기</button></div></div><div id="out"></div>`;
  const range = () => `start=${$("#f-start").value}&end=${$("#f-end").value}`;
  const load = async () => {
    const r = await api("/api/stats?" + range());
    $("#out").innerHTML = `<div class="card">진료 <b>${r.visits}</b>건 · 환자 <b>${r.patients}</b>명 · 신규 <b>${r.new_patients}</b>명</div>
      <div class="stats">${r.tables.map(([title, rows]) => `<div class="card"><h2>${title}</h2><table>${rows.map(([k, n]) => `<tr><td>${esc(k)}</td><td>${n}</td></tr>`).join("") || "<tr><td class='muted'>자료 없음</td></tr>"}</table></div>`).join("")}</div>`;
  };
  $("#go").onclick = load;
  $("#xls").onclick = () => (location.href = "/api/export?" + range());
  await load();
}

/* ── 자료 관리 ── */
function dataPage() {
  view.innerHTML = `<div class="card"><h2>전체 내보내기</h2><a class="btn main" href="/api/export">전체 자료 엑셀로 받기</a></div>
  <div class="card"><h2>기존 기록 옮기기 (엑셀)</h2>
    <p class="muted">① 입력 양식을 받아 '환자' 시트와 '진료' 시트를 채웁니다. 두 시트는 지역과 No. 로 연결됩니다.<br>
    ② 처방 칸은 한 줄에 약 하나씩 "약품명 용량 하루 3회 5일" 형식으로 적습니다.<br>
    ③ '검사' 후 문제가 없으면 '저장'을 누릅니다. 오류가 하나라도 있으면 아무것도 저장하지 않습니다.</p>
    <div class="row"><a class="btn" href="/api/import-template">입력 양식 받기</a></div>
    <div class="row"><input type="file" id="file" accept=".xlsx" aria-label="올릴 엑셀 파일"></div>
    <div class="row"><button class="btn" id="test">검사</button><button class="btn main" id="apply" disabled>저장</button></div>
    <div id="result"></div></div>`;
  const send = async apply => {
    const file = $("#file").files[0];
    if (!file) return toast("파일을 선택해 주세요.", true);
    const form = new FormData();
    form.append("file", file);
    form.append("apply", apply ? "1" : "0");
    $("#apply").disabled = true;
    const r = await api("/api/import", "POST", form);
    $("#result").innerHTML = `<p><b>${r.applied ? "저장했습니다" : "검사 결과"}</b>: 환자 ${r.patients}명, 진료 ${r.visits}건${r.skipped ? `, 이미 있어 건너뜀 ${r.skipped}건` : ""}</p>${r.errors.map(e => `<div class="tag">${esc(e)}</div>`).join("")}`;
    $("#apply").disabled = apply || r.errors.length > 0 || r.patients + r.visits === 0;
  };
  $("#file").onchange = () => { $("#apply").disabled = true; $("#result").innerHTML = ""; };
  $("#test").onclick = () => send(false);
  $("#apply").onclick = () => send(true);
}

/* ── 화면 전환 ── */
let current = location.hash;
async function route() {
  if (!stateInfo.login) return showLogin();
  $("#nav").hidden = false;
  dirty = false;
  current = location.hash;
  const hash = location.hash || "#/";
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === (/^#\/(new|load|p\/)/.test(hash) ? "#/" : hash.startsWith("#/exams") ? "#/exams" : hash)));
  const x = hash.match(/^#\/exams(?:\/(\d+))?(?:\/(\d{4}-\d\d-\d\d))?$/);
  const m = hash.match(/^#\/p\/(\d+)(?:\/(\d+))?$/);
  try {
    if (m) await patientPage(m[1], +m[2]);
    else if (/^#\/new(\/\d+)?$/.test(hash)) { suggest = await api("/api/suggest"); await newPatientPage(+hash.split("/")[2]); }
    else if (/^#\/load\/\d+$/.test(hash)) await loadPage(+hash.split("/")[2]);
    else if (hash === "#/visits") await listsPage("visits");
    else if (hash === "#/stats") await statsPage();
    else if (hash === "#/data") dataPage();
    else if (x) await examsPage(+x[1], x[2]);
    else await listsPage("patients");
  } catch { /* 안내는 api() 에서 */ }
  window.scrollTo(0, 0);
  if (showOuting) $(`details[data-key="${showOuting}"]`)?.scrollIntoView();
  showOuting = 0;
}
window.addEventListener("hashchange", () => {
  if (location.hash === current) return;
  if (dirty && !confirm("저장하지 않은 내용이 있습니다. 이동할까요?")) { location.hash = current; return; }
  route();
});
window.addEventListener("beforeunload", e => { if (dirty) e.preventDefault(); });
$("#logout").onclick = async () => { await api("/api/logout", "POST"); dirty = false; stateInfo.login = false; showLogin(); };

(async () => {
  stateInfo = await (await fetch("/api/state")).json();
  showInfo(stateInfo);
  route();
})();

/* 와이파이가 바뀌면 주소도 바뀌므로 주기적으로 다시 확인 */
setInterval(async () => {
  try { showInfo(await (await fetch("/api/state")).json()); }
  catch { $("#addr").textContent = "서버 연결 끊김"; }
}, 5000);
