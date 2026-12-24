"""병원 주문 원문 텍스트 ↔ 마스터 품목 유사도 매칭."""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from app import db
from app.config import AUTO_MATCH_THRESHOLD, CANDIDATE_THRESHOLD, MAX_CANDIDATES, SIMILARITY_BAND

_STRIP_RE = re.compile(r"[\s\-_/()\.]")


def normalize(text: str) -> str:
    text = (text or "").strip().lower()
    text = _STRIP_RE.sub("", text)
    return text


@dataclass
class Candidate:
    item: dict
    matched_alias: str
    score: float


def _score(query_norm: str, alias_norm: str) -> float:
    if not query_norm or not alias_norm:
        return 0.0
    ratio = SequenceMatcher(None, query_norm, alias_norm).ratio()
    if query_norm == alias_norm:
        return 1.0
    if query_norm in alias_norm or alias_norm in query_norm:
        # 포함 관계면 가중치를 더 준다(짧은 쪽 기준 포함 비율도 반영)
        shorter, longer = sorted((query_norm, alias_norm), key=len)
        containment = len(shorter) / len(longer)
        ratio = max(ratio, 0.75 + 0.2 * containment)
    return ratio


def _sort_key(c: Candidate):
    """유사도 구간이 높은 순 → 최근 출고일(기준일자) 순 → 유사도 순. reverse=True 로 쓴다."""
    return round(c.score * 100) // SIMILARITY_BAND, c.item.get("base_date") or "", c.score


def rank_search_results(keyword: str, items: list[dict], alias_map: dict[int, list[str]]) -> list[Candidate]:
    """검색으로 걸린 품목들을 유사도·최근 출고일 순으로 정렬한다(결과를 빼지 않는다)."""
    query_norm = normalize(keyword)
    results = []
    for item in items:
        texts = [item["order_name"], item.get("product_name"), item.get("manufacturer"),
                 *alias_map.get(item["id"], [])]
        score, text = max(((_score(query_norm, normalize(t)), t or "") for t in texts), key=lambda p: p[0])
        results.append(Candidate(item=item, matched_alias=text, score=score))
    return sorted(results, key=_sort_key, reverse=True)


def search(keyword: str) -> list[Candidate]:
    alias_map = {item["id"]: aliases for item, aliases in db.all_items_with_aliases()}
    return rank_search_results(keyword, db.search_items(keyword), alias_map)


def find_candidates(query_text: str, items_with_aliases=None) -> list[Candidate]:
    """query_text와 가장 유사한 품목 후보를 유사도·최근 출고일 순으로 반환."""
    if items_with_aliases is None:
        items_with_aliases = db.all_items_with_aliases()

    query_norm = normalize(query_text)
    best_per_item: dict[int, Candidate] = {}

    for item, aliases in items_with_aliases:
        candidates_text = [item["order_name"], *aliases]
        best_score = 0.0
        best_alias = item["order_name"]
        for alias in candidates_text:
            s = _score(query_norm, normalize(alias))
            if s > best_score:
                best_score = s
                best_alias = alias
        if best_score >= CANDIDATE_THRESHOLD:
            best_per_item[item["id"]] = Candidate(item=item, matched_alias=best_alias, score=best_score)

    ranked = sorted(best_per_item.values(), key=_sort_key, reverse=True)
    return ranked[:MAX_CANDIDATES]


def classify_match_type(candidates: list[Candidate], chosen_item_id: int) -> str:
    """사용자가 고른 품목이 1위 후보이고 점수가 임계값 이상이면 자동확인, 아니면 수동선택."""
    if candidates and candidates[0].item["id"] == chosen_item_id and candidates[0].score >= AUTO_MATCH_THRESHOLD:
        return "자동확인"
    return "수동선택"
