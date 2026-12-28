/* 게시글 종류(issue 이슈 카드 / guide 안내 글 / news 업계 뉴스) 공용 코드.
 * 화면(홈, news.html, news_view.html)과 서버 함수(api/list.js, api/article.js)가 같이 쓴다. */
(function (root) {
  var KAKAO = 'https://open.kakao.com/o/sW7nxsai';
  var CTA = '카카오톡으로 상담하기';
  var NEW_TAB = ' target="_blank" rel="noopener noreferrer"';
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var dot = function (d) { return String(d || '').replace(/-/g, '.'); };
  var kind = function (p) { return p.kind === 'issue' || p.kind === 'guide' ? p.kind : 'news'; };
  var cta = function (p) { return p.cta || CTA; };
  var isDealer = function (p) { return kind(p) !== 'news'; }; // 딜러 안내(이슈 카드 + 안내 글)

  // 출처 목록: 기본 출처(source, link) + 추가 출처(extra_sources)
  function sources(p) {
    return [{ name: p.source, url: p.link }].concat(p.extra_sources || [])
      .filter(function (s) { return s && /^https?:\/\//i.test(s.url || ''); })
      .map(function (s) { return { name: s.name || '원문', url: s.url }; });
  }
  function sourceLinks(p) {
    var s = sources(p);
    return s.length ? '<div class="srcs">' + s.map(function (x) { return '<a href="' + esc(x.url) + '"' + NEW_TAB + '>출처: ' + esc(x.name) + '</a>'; }).join('') + '</div>' : '';
  }
  // 상세 글의 원문 버튼(카드 목록은 위의 작은 글자 링크를 그대로 쓴다)
  function originButtons(p) {
    var s = sources(p);
    return s.length ? '<div class="origs">' + s.map(function (x) { return '<a class="btn-orig" href="' + esc(x.url) + '"' + NEW_TAB + '>원문 보기 · ' + esc(x.name) + ' <i>›</i></a>'; }).join('') + '</div>' : '';
  }
  // 따로 만든 이미지가 있을 때만 보여준다(기본 썸네일이면 글자 카드)
  var image = function (p) { return p.thumb && p.thumb.indexOf('news_thumbnail_default') < 0 ? p.thumb : ''; };
  var src = function (u) { return /^https?:/i.test(u) ? u : '/' + u.replace(/^\//, ''); };
  // 딜러 안내 카드: 누르면 상세 글로 간다(상담 버튼은 글 아래). 출처 링크는 카드 링크의 형제로 둔다
  function textCard(p) {
    var tag = kind(p) === 'issue' ? '정산·수수료 소식' : '안내 글';
    var th = image(p) ? '<a class="th" href="news_view.html?id=' + p.id + '" tabindex="-1" aria-hidden="true"><img loading="lazy" src="' + esc(image(p)) + '" alt=""></a>' : '';
    return '<article class="bc issue">' + th + '<a class="tx" href="news_view.html?id=' + p.id + '"><time>' + esc(dot(p.date)) + ' · ' + tag + '</time><h3>' + esc(p.title) +
      '</h3><p>' + esc(p.summary) + '</p><span class="go">자세히 보기 <i>›</i></span></a>' + sourceLinks(p) + '</article>';
  }
  // 상세 본문: 이슈 카드는 '무슨 일인가 / 내 상황 점검' 으로 나눠 보여준다
  function detail(p) {
    var body = String(p.body || '').trim(), sum = String(p.summary || '').trim();
    var hero = image(p) ? '<div class="hero-img"><img src="' + esc(src(image(p))) + '" alt=""></div>' : '';
    if (kind(p) === 'issue') {
      return hero + '<h2 class="sec">무슨 일인가</h2><div class="body">' + esc(sum) + '</div>' +
        (body ? '<h2 class="sec">내 상황 점검</h2><div class="body">' + esc(body) + '</div>' : '') +
        (sources(p).length ? '<h2 class="sec">출처</h2>' : '') + originButtons(p);
    }
    return hero + '<div class="body">' + esc(body || sum) + '</div>' + originButtons(p); // 안내 글
  }
  function ctaButton(p) {
    return '<div class="kcta"><a href="' + KAKAO + '"' + NEW_TAB + '>' + esc(cta(p)) + '</a></div>';
  }
  var api = { KAKAO: KAKAO, kind: kind, isDealer: isDealer, image: image, cta: cta, sources: sources, sourceLinks: sourceLinks, textCard: textCard, detail: detail, ctaButton: ctaButton };
  if (typeof module === 'object' && module.exports) module.exports = api; else root.Kinds = api;
})(this);
