"""마감일정과 제약사의 연결 — 마감표에서 읽은 이름이 작업 엑셀의 어느 제약사인지 정하는 일을 한곳에서 한다.

저장은 읽은 그대로(날짜·이름·시각·공지 여부)이고, 연결은 보여줄 때마다 다시 계산한다(link).
그래서 엑셀에 새 제약사가 생기거나 사용자가 규칙을 바꾸면 이미 불러온 마감표에도, 다시 불러온 마감표에도 바로 적용된다.

사용자 규칙(Rules) 세 가지:
  fix     이름 고치기   — 마감표에서 잘못 읽힌 이름 → 바른 이름
  alias   같은 회사     — 마감표 이름 → 엑셀 제약사 ('-' = 우리 거래 없음)
  follow  같은 마감일   — 마감표에 따로 안 적히는 엑셀 제약사 → 날짜를 따를 마감표 제약사
연결 순서: 이름 고치기 → 같은 회사 → 같은 이름 → 비슷한 이름(0.8 이상, 오독 보정) → 연결 안 됨.
"""
import re
from dataclasses import dataclass, field

from shared import names

AUTO_FIX = 0.8
_HANGUL_OK = re.compile(r"^[가-힣0-9A-Za-z()·.\- ]+$")
KINDS = ("fix", "alias", "follow")
NO_TRADE = "-"
# 규칙 파일이 아직 없을 때의 시작값 (2026-11-30 사용자 확인: 라이트팜텍은 에스디파마 마감, 킵스를 킴스로 읽는 오독)
_START = dict(fix=[("킴스바이오파마", "킵스바이오파마")], follow=[("라이트팜텍", "에스디파마")])


@dataclass
class Deadline:
    day: int
    name: str
    hour: "int | None" = None      # 마감 시각(시). None = 하루 종일
    notice: bool = False           # 제약사가 아닌 안내 문구(예: '코드등록도 마감')

    def to_json(self):
        return dict(day=self.day, name=self.name, hour=self.hour, notice=self.notice)

    @classmethod
    def from_json(cls, d):
        return cls(int(d["day"]), d["name"], d.get("hour"), bool(d.get("notice")))


@dataclass
class Rules:
    """사용자 규칙. 각 목록은 [(from, to)] 이고 from 은 정규화한 이름(norm)으로 비교한다."""
    fix: list = field(default_factory=list)
    alias: list = field(default_factory=list)
    follow: list = field(default_factory=list)

    def get(self, kind, name):
        k = names.norm(name)
        return next((to for frm, to in getattr(self, kind) if names.norm(frm) == k), None)

    def set(self, kind, frm, to):
        """규칙을 넣는다(같은 from 이 있으면 바꾼다). 말이 안 되는 값이면 ValueError."""
        frm, to = (frm or "").strip(), (to or "").strip()
        if kind not in KINDS:
            raise ValueError("알 수 없는 규칙 종류입니다")
        if not names.norm(frm) or not (names.norm(to) or kind == "alias" and to == NO_TRADE):
            raise ValueError("두 칸을 모두 입력해 주세요")
        if frm == to or kind == "follow" and names.norm(frm) == names.norm(to):
            raise ValueError("두 이름이 같습니다")
        self.remove(kind, frm)
        getattr(self, kind).append((frm, to))

    def remove(self, kind, frm):
        k = names.norm(frm)
        setattr(self, kind, [(f, t) for f, t in getattr(self, kind) if names.norm(f) != k])

    def to_json(self):
        return {kind: [{"from": f, "to": t} for f, t in getattr(self, kind)] for kind in KINDS}

    @classmethod
    def from_json(cls, d):
        return cls(**{kind: [(r["from"], r["to"]) for r in d.get(kind, [])] for kind in KINDS})

    @classmethod
    def start(cls, old_aliases=None):
        """처음 쓰는 규칙. old_aliases = 예전 aliases.json {정규화 이름: 엑셀 표기 또는 '-'}."""
        return cls(fix=list(_START["fix"]), alias=list((old_aliases or {}).items()), follow=list(_START["follow"]))


@dataclass
class Link:
    deadline: Deadline
    name: str                      # 이름 고치기·오독 보정을 거친 마감표 이름
    targets: list                  # [(엑셀 제약사, 'ok'|'fixed'|'alias'|'follow')]
    ignored: bool = False          # 사용자가 '우리 거래 없음'으로 둔 이름


def tidy(name):
    """엑셀이 없어도 고칠 수 있는 일관된 오독: '팜'→'팡'·'팝'(제약사 이름에는 이 두 글자가 거의 없다), 빠진 닫는 괄호."""
    name = name.replace("팡", "팜").replace("팝", "팜")
    return name + ")" * max(name.count("(") - name.count(")"), 0)


def corrected(name, book, rules=None):
    """마감표에서 읽은 이름을 바른 글자로. 엑셀에 그대로 있는 이름은 오독 보정을 하지 않는다."""
    name = (rules and rules.get("fix", name)) or name
    return name if names.norm(name) in book.latest else tidy(name)


def resolve(name, book, rules=None):
    """(엑셀 표기, 'alias'|'ok'|'fixed') — 연결 안 되면 (None, 'none'), 거래 없음이면 (None, 'ignored')."""
    good = corrected(name, book, rules)
    k = names.norm(good)
    same = rules and rules.get("alias", good)
    if same == NO_TRADE:
        return None, "ignored"
    if same and names.norm(same) in book.latest:
        return book.latest[names.norm(same)], "alias"
    if k in book.latest:
        return book.latest[k], "ok" if k == names.norm(name) else "fixed"
    best, _ = book.closest(good, threshold=AUTO_FIX)
    if best:
        return best, "fixed"
    return None, "none"


def link(deadlines, book, rules=None):
    """마감일정(공지 제외) → [Link]. 한 마감일이 여러 제약사에 적용될 수 있다(같은 마감일 규칙)."""
    rules = rules or Rules()
    found = [(d, corrected(d.name, book, rules), resolve(d.name, book, rules)) for d in deadlines if not d.notice]
    listed = {names.norm(pharma or name) for _, name, (pharma, _) in found}      # 마감표에 직접 적힌 곳
    out = []
    for d, name, (pharma, how) in found:
        targets = [(pharma, how)] if pharma else []
        lead = names.norm(pharma or name)
        # '라이트팜텍_토피렌' 같은 표기도 앞부분으로 잡는다. 마감표에 직접 적힌 곳은 자기 날짜를 쓴다
        targets += [(book.latest[k], "follow") for frm, to in rules.follow if names.norm(to) == lead
                    for k in book.latest if k.startswith(names.norm(frm)) and k not in listed]
        out.append(Link(d, name, targets, how == "ignored"))
    return out


def looks_garbled(text):
    """한글 이름 칸인데 영문 조각이 섞여 깨진 것으로 보이는가."""
    t = text or ""
    hangul = len(re.findall(r"[가-힣]", t))
    latin = len(re.findall(r"[A-Za-z]", t))
    return hangul < 2 or latin > 0 and latin >= hangul or not _HANGUL_OK.match(t)


def from_entries(entries, book, reread=None, rules=None):
    """OCR 결과 → [Deadline]. 깨진 글자는 다른 방식으로 다시 읽어 이번 달 제약사와 맞는 걸 고른다."""
    out = []
    for e in entries:
        if e.is_notice:
            out.append(Deadline(e.day, e.name, e.hour, True))
            continue
        name, hour = e.name, e.hour
        if reread and looks_garbled(name) and resolve(name, book, rules)[0] is None:
            from collections import Counter
            from deadline_ocr import Entry
            alts = [Entry(e.day, t) for t in reread(e)]
            hit = next((a for a in alts if resolve(a.name, book, rules)[0]), None)
            if hit:                                   # 이번 달 제약사와 맞는 읽기가 있으면 그것
                name, hour = hit.name, hour if hour is not None else hit.hour
            else:                                     # 없으면(이번 달 거래 없는 제약사) 깨지지 않은 읽기 중 가장 많이 나온 것
                clean = Counter(a.name for a in alts if not looks_garbled(a.name))
                if clean:
                    name = max(clean.items(), key=lambda kv: (kv[1], len(kv[0])))[0]
                    hour = hour if hour is not None else next((a.hour for a in alts if a.name == name and a.hour), None)
        out.append(Deadline(e.day, name, hour))
    return out
