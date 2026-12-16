import re
from functools import lru_cache

import openpyxl

FIELDS = ["성분", "보험코드", "제약사명", "제품명", "대조의약품", "약가", "요율", "비고"]


def _norm(s):
    if s is None:
        return ""
    return str(s).replace("\n", "").replace(" ", "").strip()


def _find_header(ws, max_scan_rows=15):
    """첫 max_scan_rows행 안에서 필요한 필드명이 가장 많이 일치하는 행을 헤더로 판단한다."""
    best = None
    best_score = 0
    for r_idx, row in enumerate(
        ws.iter_rows(min_row=1, max_row=max_scan_rows, values_only=True), start=1
    ):
        mapping = {}
        for c_idx, val in enumerate(row, start=1):
            key = _norm(val)
            for field in FIELDS:
                if key == field:
                    mapping[field] = c_idx
        score = len(mapping)
        if score > best_score:
            best_score = score
            best = (r_idx, mapping)
    if best and "제품명" in best[1] and "성분" in best[1]:
        return best
    return None


def _get_font_color(cell):
    """셀의 글자색을 '#RRGGBB' 문자열로 반환한다. 기본(검정) 색이면 None."""
    font = cell.font
    if font is None or font.color is None:
        return None
    color = font.color
    if color.type != "rgb":
        return None
    rgb = color.rgb
    if not isinstance(rgb, str) or len(rgb) < 6:
        return None
    rgb = rgb[-6:].upper()
    if rgb == "000000":
        return None
    return "#" + rgb


def load_rate_sheet(path):
    """
    기준 엑셀 파일을 읽어 (rows, field_map, sheet_name)을 반환한다.
    rows: 각 항목이 {field: value} 인 dict 리스트 (FIELDS 중 실제 존재하는 필드만 포함)
    각 row에는 원본의 글자색을 담은 "_row_color"("#RRGGBB" 또는 None)도 포함된다.
    field_map: {field: 원본 열 번호} - 실제 발견된 필드만 포함
    시트가 여러 개면 필요한 헤더가 가장 잘 매칭되는 시트를 자동 선택한다.
    """
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    try:
        best_sheet = None
        best_header = None
        best_score = 0
        for name in wb.sheetnames:
            ws = wb[name]
            found = _find_header(ws)
            if found and len(found[1]) > best_score:
                best_score = len(found[1])
                best_sheet = name
                best_header = found

        if best_header is None:
            raise ValueError(
                "필요한 컬럼(제품명, 성분 등)을 찾을 수 없습니다.\n"
                "엑셀 헤더에 '제품명'과 '성분' 열이 있는지 확인해주세요."
            )

        header_row, field_map = best_header
        col_to_field = {c: f for f, c in field_map.items()}
        ws = wb[best_sheet]

        rows = []
        for row_cells in ws.iter_rows(min_row=header_row + 1):
            row_vals = {}
            has_data = False
            row_color = None
            for c_idx, field in col_to_field.items():
                cell = row_cells[c_idx - 1] if c_idx - 1 < len(row_cells) else None
                v = cell.value if cell is not None else None
                if v is not None and v != "":
                    has_data = True
                row_vals[field] = v
                if row_color is None and cell is not None:
                    row_color = _get_font_color(cell)
            if has_data:
                row_vals["_row_color"] = row_color
                rows.append(row_vals)

        return rows, field_map, best_sheet
    finally:
        wb.close()


# 검색어 끝에 붙는 질문 말. 글자 그대로 찾아서 결과가 없을 때만 떼어낸다.
_NOISE_TAIL_RE = re.compile(
    r"\s*(?:요율|수수료율|수수료|약가|가격|얼마(?:야|예요|에요|인가요|인지)?|"
    r"(?:알려|찾아|보여)\s*(?:줘요|줘|주세요|줄래)?|검색(?:해\s*줘|해\s*주세요)?|좀)"
    r"(?:은|는|이|을|를|도|과|와)?[\s?!.~]*$"
)
_TERM_PAREN_RE = re.compile(r"\(([^()]*)\)")
_VOWEL_JUNG = {1: 5, 3: 5, 7: 5, 10: 11, 15: 11}  # ㅐㅒㅖ→ㅔ, ㅙㅞ→ㅚ (중성 번호)
FUZZY_MIN_LEN = 3  # 이보다 짧은 검색어는 엉뚱한 약이 걸리므로 한 글자 오타를 허용하지 않는다


@lru_cache(maxsize=65536)
def _compact(s):
    return re.sub(r"\s+", "", str(s or "")).lower()


@lru_cache(maxsize=None)
def _split_syllable(ch):
    """한글 음절을 (초성, 중성, 종성)으로. 발음이 같은 모음은 같은 값으로 묶는다."""
    code = ord(ch) - 0xAC00
    if not 0 <= code < 11172:
        return ch
    jung = code // 28 % 21
    return code // 588, _VOWEL_JUNG.get(jung, jung), code % 28


@lru_cache(maxsize=65536)
def _split_text(s):
    return [_split_syllable(c) for c in s]


def _find_similar(term, text, max_diff):
    """text에서 term과 자모 max_diff개 이내로 다른 부분의 시작 위치. 없으면 -1."""
    q = _split_text(term)
    t = _split_text(text)
    for start in range(len(t) - len(q) + 1):
        diff = 0
        for k, x in enumerate(q):
            y = t[start + k]
            if x == y:
                continue
            if isinstance(x, tuple) and isinstance(y, tuple):
                diff += sum(i != j for i, j in zip(x, y))
            else:
                diff = max_diff + 1  # 숫자·영문이 다르면 다른 약이다
            if diff > max_diff:
                break
        if diff <= max_diff:
            return start
    return -1


def _strip_noise(term):
    while True:
        stripped = _NOISE_TAIL_RE.sub("", term).strip(" ?!.~")
        if stripped == term:
            return term
        term = stripped


def _search_literal(rows, term, fields, exact):
    low = term.lower()
    if exact:
        return [i for i, r in enumerate(rows)
                if any(str(r.get(f) or "").strip() == term for f in fields)]
    return [i for i, r in enumerate(rows)
            if any(low in str(r.get(f) or "").lower() for f in fields)]


def _search_term(rows, term, fields, exact):
    """검색어 하나를 찾아 (행 번호 목록, 안내 문구 또는 None)을 돌려준다."""
    hits = _search_literal(rows, term, fields, exact)
    if hits:
        return hits, None

    cleaned = _strip_noise(term)
    if not cleaned:
        return [], None  # "요율알려줘"처럼 약 이름이 없는 말은 무시
    hits = _search_literal(rows, cleaned, fields, exact)
    if hits:
        return hits, None

    # 제품명(제약사): 괄호 안은 제약사명(또는 검색 대상), 괄호 밖은 제품명 → 둘 다 맞아야 한다.
    quals = [q for q in map(_compact, _TERM_PAREN_RE.findall(cleaned)) if q]
    name = _compact(_TERM_PAREN_RE.sub(" ", cleaned))
    if not name and not quals:
        return [], f"'{term}' 없음"

    candidates = [] if quals else range(len(rows))
    for i, r in enumerate(rows if quals else []):
        others = [_compact(r.get(f)) for f in ["제약사명", *fields]]
        if all(any(_find_similar(q, o, 0) >= 0 for o in others) for q in quals):
            candidates.append(i)

    if exact:
        hits = [i for i in candidates
                if not name or any(_compact(rows[i].get(f)) == name for f in fields)]
        return hits, None if hits else f"'{term}' 없음"

    hits = [i for i in candidates
            if any(name in _compact(rows[i].get(f)) for f in fields)]
    if hits:
        return hits, None

    # 오타: 발음이 같은 모음(ㅐ/ㅔ 등)만 다른 것 → 자모 하나가 다른 것 순으로 넓힌다.
    for max_diff in (0, 1) if len(name) >= FUZZY_MIN_LEN else (0,):
        found = []
        for i in candidates:
            for f in fields:
                text = _compact(rows[i].get(f))
                pos = _find_similar(name, text, max_diff)
                if pos >= 0:
                    hits.append(i)
                    word = text[pos:pos + len(name)]
                    if word not in found:
                        found.append(word)
                    break
        if hits:
            shown = ", ".join(found[:3]) + (" 등" if len(found) > 3 else "")
            return hits, f"'{name}' 대신 비슷한 이름: {shown}"
    return [], f"'{term}' 없음"


def search_rows(rows, keyword, search_fields, exact=False):
    """
    (결과 행 목록, 안내 문구 목록)을 돌려준다.
    keyword는 콤마(,)로 여러 단어를 구분하며 하나라도 맞으면 포함(OR 검색).
    단어마다 글자 그대로 먼저 찾고, 없을 때만 질문 말 제거 → 제품명(제약사) → 오타 순으로 넓힌다.
    """
    raw = (keyword or "").replace("（", "(").replace("）", ")").strip()
    terms = [t.strip() for t in raw.split(",") if t.strip()]
    if not terms:
        return list(rows), []

    matched = set()
    notes = []
    for term in terms:
        hits, note = _search_term(rows, term, search_fields, exact)
        matched.update(hits)
        if note:
            notes.append(note)
    return [rows[i] for i in sorted(matched)], notes


_PAREN_RE = re.compile(r"\([^)]*\)")
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


def _split_components(ingredient):
    s = _PAREN_RE.sub(" ", str(ingredient or ""))
    return [p.strip() for p in s.split("/") if p.strip()]


def default_sort_key(row):
    """
    기본 정렬 키: 성분 → 약가(오름) → 요율(내림) (동률이면 제품명).
    성분은 (복합제 여부, 성분명, 함량 숫자들) 순으로 비교해
    단일제(5/10/20mg 순)가 먼저, 복합제는 아래쪽으로 간다.
    성분명은 괄호 내용·숫자·염(calcium 등)을 무시하고 각 성분의 첫 단어만 쓴다.
    """
    comps = _split_components(row.get("성분"))
    names = []
    strengths = []
    for c in comps:
        m = _NUM_RE.search(c)
        strengths.append(float(m.group(1)) if m else 0.0)
        head = _NUM_RE.split(c)[0].strip().lower()
        names.append(head.split()[0] if head else "")
    is_combo = 1 if len(comps) > 1 else 0

    price = row.get("약가")
    price = float(price) if isinstance(price, (int, float)) else float("inf")
    rate = row.get("요율")
    rate = -float(rate) if isinstance(rate, (int, float)) else float("inf")

    return (
        is_combo,
        names,
        strengths,
        price,
        rate,
        str(row.get("제품명") or ""),  # 약가·요율이 모두 같을 때만 쓰는 마지막 기준
    )


def format_value(field, value):
    """표시용 문자열 포맷팅."""
    if value is None:
        return ""
    if field == "요율":
        if isinstance(value, (int, float)):
            return f"{value * 100:.1f}%"
        return str(value)
    if field == "약가":
        if isinstance(value, (int, float)):
            if float(value).is_integer():
                return f"{int(value):,}"
            return f"{value:,.2f}"
        return str(value)
    return str(value)
