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
const choice = (name, label, value, options) =>
  `<div><label for="f-${name}">${label}</label><select id="f-${name}" name="${name}">${options.map(([v, t]) => `<option value="${v}" ${v === value ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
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
  $("#addr").textContent = s.address ? "접속 주소 " + s.address : "와이파이 연결 없음";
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

/* ── 환자 목록 ── */
async function listPage() {
  view.innerHTML = `<div class="card"><input id="q" placeholder="성명, No., 연락처, 생년월일로 검색" aria-label="환자 검색"></div>
    <div class="card scroll"><table><thead><tr><th>No.</th><th>성명</th><th>성별</th><th>나이</th><th>국적</th><th>최근 진료</th><th>횟수</th></tr></thead><tbody></tbody></table><p class="muted" id="empty" hidden></p></div>`;
  let seq = 0;
  const load = async () => {
    const my = ++seq, q = $("#q").value;
    const rows = await api("/api/patients?q=" + encodeURIComponent(q));
    if (my !== seq || !$("#q")) return;
    $("tbody", view).innerHTML = rows.map(p => `<tr class="link" tabindex="0" data-id="${p.id}"><td>${esc(p.chart_no)}</td><td><b>${esc(p.name)}</b></td><td>${esc(p.sex)}</td><td>${esc(age(p))}</td><td>${esc(p.nationality)}</td><td>${esc(p.last_visit)}</td><td>${p.visit_count}</td></tr>`).join("");
    $("#empty").hidden = rows.length > 0;
    $("#empty").innerHTML = q ? `검색 결과가 없습니다. <a href="#/new">새 환자 등록</a>` : `등록된 환자가 없습니다. <a href="#/new">새 환자 등록</a>`;
  };
  $("#q").oninput = load;
  const open = e => { const tr = e.target.closest("tr[data-id]"); if (tr && (e.type === "click" || e.key === "Enter")) location.hash = "#/p/" + tr.dataset.id; };
  view.querySelector("tbody").onclick = open;
  view.querySelector("tbody").onkeydown = open;
  $("#q").focus();
  await load();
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

function patientForm(p) {
  return `<form id="pform">
  <h3>인적사항</h3><div class="grid">
    ${field("chart_no", "No. (비우면 자동)", p.chart_no)}${field("name", "성명 *", p.name, "required")}
    ${nationalityField(p)}
    ${choice("sex", "성별", p.sex || "", [["", "-"], ["M", "남 (M)"], ["F", "여 (F)"]])}
    ${field("birth", "생년월일 (예: 19800305)", p.birth, 'inputmode="numeric"')}
    ${field("age", "나이 (생년월일 모를 때)", p.age, 'inputmode="numeric"')}
    ${field("job", "직업", p.job)}${field("phone", "연락처", p.phone, 'inputmode="tel"')}
    ${field("address", "주소", p.address, "", "wide")}
  </div>
  <h3>과거력·가족력 (P/H &amp; F/H)</h3>
  <div class="checks">${check("dm", "당뇨 D.M", p.dm)}${check("htn", "고혈압 HTN", p.htn)}${check("al_atopy", "아토피", p.al_atopy)}${check("al_asthma", "천식", p.al_asthma)}${check("al_rhinitis", "비염", p.al_rhinitis)}</div>
  <div class="grid">
    ${naField("ca_hx", "암 병력 Ca.Hx", p)}${naField("al_drug", "약 알레르기", p)}${naField("al_food", "음식 알레르기", p)}${naField("al_others", "기타", p)}
    ${yesNo("smoking", "흡연", p)}${field("smoking_amt", "개비/일", p.smoking_amt)}
    ${yesNo("alcohol", "음주", p)}${field("alcohol_freq", "회/주", p.alcohol_freq)}${field("alcohol_amt", "1회 소주(병)", p.alcohol_amt)}
    ${area("history", "메모", p.history)}
  </div>
  <div class="row"><button class="btn main" type="submit">${p.id ? "인적사항 저장" : "등록하고 진료 입력"}</button></div>
  </form>`;
}

function newPatientPage() {
  view.innerHTML = `<div class="card"><h2>환자 등록</h2><p class="muted" id="dup"></p>${patientForm({})}</div>${datalists()}`;
  const name = $("#f-name");
  name.onchange = async () => {
    const same = (await api("/api/patients?q=" + encodeURIComponent(name.value))).filter(p => p.name === name.value.trim());
    $("#dup").innerHTML = same.length ? "같은 이름이 있습니다: " + same.map(p => `<a href="#/p/${p.id}">No.${esc(p.chart_no)} ${esc(p.birth || age(p))}</a>`).join(", ") : "";
  };
  bindPatientForm($("#pform"));
  onSubmit($("#pform"), async data => {
    const { id } = await api("/api/patients", "POST", patientData(data));
    dirty = false;
    toast("등록했습니다.");
    location.hash = "#/p/" + id;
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

function visitHtml(v) {
  const vit = [["BP", v.bp], ["Pulse", v.pulse], ["Temp", v.temp], ["Wt", v.weight], ["Glu", v.glucose]].filter(x => x[1]).map(x => `${x[0]} ${esc(x[1])}`).join(" · ");
  const line = (t, x) => x ? `<p><b>${t}</b> ${esc(x)}</p>` : "";
  return `<div class="visit"><div class="row" style="margin:0"><b>${esc(v.visit_date)}</b><span class="muted">${esc(v.place)} ${esc(v.writer)}</span><span class="spacer"></span><button type="button" class="btn" data-edit="${v.id}">수정</button></div>
    <p class="muted">${vit}</p>${line("C/C", v.cc)}${line("P/I", v.pi)}${line("Imp.", v.imp)}${line("경과·처치", v.treatment)}${line("처방", rxText(v.rx))}</div>`;
}

function visitForm(v) {
  return `<h2>${v.id ? esc(v.visit_date) + " 진료 수정" : "새 진료 기록"}</h2><form id="vform">
  <div class="grid">
    ${field("visit_date", "진료일", v.visit_date, 'type="date" required')}
    ${field("place", "진료장소", v.place, 'list="dl-place"')}
    ${field("writer", "기록자", v.writer, 'list="dl-writer"')}
  </div>
  <h3>활력징후</h3><div class="grid">
    ${field("bp", "혈압 (mmHg)", v.bp, 'placeholder="120/80"')}${field("pulse", "맥박 (회/분)", v.pulse, 'inputmode="numeric"')}
    ${field("temp", "체온 (℃)", v.temp, 'inputmode="decimal"')}${field("weight", "체중 (kg)", v.weight, 'inputmode="decimal"')}${field("glucose", "혈당", v.glucose)}
  </div>
  <h3>진료 내용</h3><div class="grid">
    ${area("cc", "C/C (주호소)", v.cc)}${area("pi", "P/I (현병력)", v.pi)}
    ${field("imp", "Imp. (진단)", v.imp, 'list="dl-imp"', "wide")}
    ${area("treatment", "경과 · 처치", v.treatment)}
  </div>
  <h3>처방약</h3><div id="rx">${(v.rx?.length ? v.rx : [{}]).map(rxRow).join("")}</div>
  <button type="button" class="btn" id="addrx">+ 약 추가</button>
  <div class="row">
    <button class="btn main" type="submit" value="stay">저장</button>
    <button class="btn" type="submit" value="next">저장하고 다음 환자</button>
    ${v.id ? `<span class="spacer"></span><button type="button" class="btn" id="cancel">취소</button><button type="button" class="btn danger" id="delv">이 진료 삭제</button>` : ""}
  </div></form>`;
}

async function patientPage(id) {
  const [p, s] = await Promise.all([api("/api/patients/" + id), api("/api/suggest")]);
  suggest = s;
  const has = v => v && v.toUpperCase() !== "N/A";
  const tags = [p.dm && "당뇨", p.htn && "고혈압", has(p.ca_hx) && "암: " + p.ca_hx, has(p.al_drug) && "약 알레르기: " + p.al_drug, has(p.al_food) && "음식 알레르기: " + p.al_food, has(p.al_others) && "기타: " + p.al_others].filter(Boolean);
  view.innerHTML = `<div class="card">
      <div class="row" style="margin:0"><h2 style="margin:0">No.${esc(p.chart_no)} ${esc(p.name)}</h2>
      <span class="muted">${esc([p.sex, age(p) && age(p) + "세", p.nationality, p.phone].filter(Boolean).join(" · "))}</span><span class="spacer"></span>
      <a class="btn main" href="/print/${p.id}" target="_blank">진료기록부 인쇄</a><a class="btn" href="/word/${p.id}">워드 받기</a></div>
      <div>${tags.map(t => `<span class="tag">${esc(t)}</span>`).join("")}</div>
      <details><summary>인적사항·과거력 보기/수정</summary>${patientForm(p)}
        <div class="row"><span class="spacer"></span><button type="button" class="btn danger" id="delp">환자 삭제</button></div></details>
    </div>
    <div class="card" id="vbox"></div>
    <div class="card"><h2>지난 진료 ${p.visits.length}건</h2>${[...p.visits].reverse().map(visitHtml).join("") || `<p class="muted">아직 진료 기록이 없습니다.</p>`}</div>
    ${datalists()}`;

  bindPatientForm($("#pform"));
  onSubmit($("#pform"), async data => {
    await api("/api/patients/" + p.id, "PUT", { ...patientData(data), version: p.version });
    toast("인적사항을 저장했습니다.");
    const pending = dirtyVisit();
    if (pending) p.version++;
    else { dirty = false; patientPage(id); }
  });

  let visitDirty = false;
  const dirtyVisit = () => visitDirty;

  const showForm = v => {
    visitDirty = false;
    const box = $("#vbox");
    box.innerHTML = visitForm(v);
    const form = $("#vform");
    form.addEventListener("input", () => (visitDirty = true));
    $("#addrx").onclick = () => $("#rx").insertAdjacentHTML("beforeend", rxRow());
    $("#rx").onclick = e => { if (e.target.closest("[data-del]")) { e.target.closest(".rx-row").remove(); visitDirty = dirty = true; } };
    onSubmit(form, async (data, mode) => {
      data.rx = [...form.querySelectorAll(".rx-row")].map(row => Object.fromEntries([...row.querySelectorAll("[data-k]")].map(i => [i.dataset.k, i.value])));
      localStorage.setItem("last", JSON.stringify({ place: data.place, writer: data.writer, date: data.visit_date, saved: today() }));
      const url = `/api/patients/${p.id}/visits`;
      if (v.id) await api(`${url}/${v.id}`, "PUT", { ...data, version: v.version });
      else await api(url, "POST", data);
      dirty = false;
      toast("진료 기록을 저장했습니다.");
      if (mode === "next") location.hash = "#/";
      else patientPage(id);
    });
    if (v.id) {
      $("#cancel").onclick = () => { dirty = false; patientPage(id); };
      $("#delv").onclick = async () => {
        if (!confirm(`${v.visit_date} 진료 기록을 삭제할까요? 되돌릴 수 없습니다.`)) return;
        await api("/api/visits/" + v.id, "DELETE");
        dirty = false;
        patientPage(id);
      };
    }
  };

  /* 장소·기록자·진료일은 오늘 이 기기에서 마지막에 쓴 값을 이어받는다(종이 기록 옮겨 적기 편하게) */
  let last = JSON.parse(localStorage.getItem("last") || "{}");
  const fresh = last.saved === today();
  showForm({ visit_date: (fresh && last.date) || today(), place: last.place || "", writer: last.writer || "" });
  view.querySelectorAll("[data-edit]").forEach(b => (b.onclick = () => {
    if (visitDirty && !confirm("작성 중인 진료 내용을 버릴까요?")) return;
    showForm(p.visits.find(v => v.id === +b.dataset.edit));
    $("#vbox").scrollIntoView();
  }));
  $("#delp").onclick = async () => {
    if (prompt(`환자와 모든 진료 기록이 삭제됩니다. 삭제하려면 성명(${p.name})을 입력하세요.`) !== p.name) return;
    await api("/api/patients/" + p.id, "DELETE");
    dirty = false;
    location.hash = "#/";
  };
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
    <p class="muted">① 입력 양식을 받아 '환자' 시트와 '진료' 시트를 채웁니다. 두 시트는 No. 로 연결됩니다.<br>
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
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === hash));
  const m = hash.match(/^#\/p\/(\d+)$/);
  try {
    if (m) await patientPage(m[1]);
    else if (hash === "#/new") { suggest = await api("/api/suggest"); newPatientPage(); }
    else if (hash === "#/stats") await statsPage();
    else if (hash === "#/data") dataPage();
    else await listPage();
  } catch { /* 안내는 api() 에서 */ }
  window.scrollTo(0, 0);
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
