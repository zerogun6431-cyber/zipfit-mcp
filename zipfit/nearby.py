"""'헬스장 가까운 방'처럼 특정 장소가 아니라 시설 종류로 물을 때.

- 매물 정보에 있는 시설(편의점·카페·약국·버스정류장·세탁소·대형마트·지하철역)은 매물마다 적힌 도보 분을 쓴다.
- 그 밖의 시설(헬스장·도서관·스터디카페·코인세탁방 등)은 카카오 키워드 검색으로 신촌·홍대권의 해당 시설을 모두 찾고,
  방마다 가장 가까운 곳을 고른다. 카카오 응답은 저장하지 않고 요청마다 새로 조회한다(정책).
  키워드 검색은 한 번에 45곳까지만 주므로, 결과가 더 많은 구역은 4등분해서 다시 찾는다.
"""
from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from typing import Any

from . import kakao
from .places import haversine_km
from .rooms import Room


@dataclass(frozen=True)
class Category:
    name: str                 # 화면에 보일 이름
    query: str = ""           # 카카오 키워드(매물 정보 시설이면 비움)
    match: tuple[str, ...] = ()   # 카카오 결과의 업종(category_name)이나 이름에 이 말이 있어야 인정
    facility: str | None = None   # 매물 정보 시설 이름(rooms.FACILITY_KINDS)


CATEGORIES: dict[str, Category] = {
    # 매물 정보에 도보 분이 있는 시설
    "편의점": Category("편의점", facility="편의점"),
    "카페": Category("카페", facility="카페"),
    "약국": Category("약국", facility="약국"),
    "버스정류장": Category("버스정류장", facility="버스정류장"),
    "세탁소": Category("세탁소", facility="세탁소"),
    "대형마트": Category("대형마트", facility="대형마트"),
    "지하철역": Category("지하철역", facility="지하철역"),
    # 카카오로 찾는 시설
    "헬스장": Category("헬스장", "헬스장", ("헬스", "피트니스")),
    "필라테스": Category("필라테스", "필라테스", ("필라테스",)),
    "요가": Category("요가원", "요가", ("요가",)),
    "도서관": Category("도서관", "도서관", ("도서관",)),
    "독서실": Category("독서실", "독서실", ("독서실",)),
    "스터디카페": Category("스터디카페", "스터디카페", ("스터디카페", "스터디룸")),
    "코인세탁방": Category("코인세탁방", "코인세탁", ("빨래방", "코인", "세탁")),
    "PC방": Category("PC방", "PC방", ("PC방", "피씨방")),
    "공원": Category("공원", "공원", ("공원",)),
    "다이소": Category("다이소", "다이소", ("다이소",)),
    "올리브영": Category("올리브영", "올리브영", ("올리브영",)),
}
ALIASES = {
    "편의점": "편의점", "카페": "카페", "커피숍": "카페", "약국": "약국", "버스정류장": "버스정류장", "정류장": "버스정류장",
    "버스": "버스정류장", "세탁소": "세탁소", "마트": "대형마트", "대형마트": "대형마트", "지하철역": "지하철역", "지하철": "지하철역",
    "헬스장": "헬스장", "헬스": "헬스장", "헬스클럽": "헬스장", "피트니스": "헬스장", "피트니스센터": "헬스장", "짐": "헬스장",
    "필라테스": "필라테스", "요가": "요가", "요가원": "요가", "도서관": "도서관", "독서실": "독서실",
    "스터디카페": "스터디카페", "스카": "스터디카페", "코인세탁방": "코인세탁방", "코인세탁": "코인세탁방",
    "빨래방": "코인세탁방", "코인빨래방": "코인세탁방", "셀프빨래방": "코인세탁방", "pc방": "PC방", "피시방": "PC방",
    "피씨방": "PC방", "공원": "공원", "다이소": "다이소", "올리브영": "올리브영",
}
# '신촌 헬스장', '헬스장 근처'처럼 시설 이름 앞뒤에 붙는 말(띄어 쓴 경우만 뗀다: '신촌역'은 그대로 장소)
FILLER = {"신촌", "홍대", "이대", "연대", "서강대", "합정", "연남", "마포", "서대문", "근처", "주변", "가까운", "가까이",
          "있는", "옆", "앞", "많은", "곳", "쪽", "동네", "근방"}
PAGE_SIZE = 15
PAGEABLE = 45      # 카카오 키워드 검색이 한 번에 주는 최대 개수
MAX_DEPTH = 3      # 4등분 반복 횟수(최대 64구역)
MARGIN_DEG = 0.004  # 매물 범위 바깥으로 약 400m까지 찾는다


def category_of(query: str | None) -> Category | None:
    if not query:
        return None
    words = [w for w in query.replace(",", " ").split() if w]
    rest = [w for w in words if w not in FILLER]
    if len(rest) != 1:
        return None
    key = ALIASES.get(rest[0].lower().removesuffix("들"))
    return CATEGORIES[key] if key else None


def area_rect(rooms: list[Room]) -> tuple[float, float, float, float]:
    lngs, lats = [r.lng for r in rooms], [r.lat for r in rooms]
    return (min(lngs) - MARGIN_DEG, min(lats) - MARGIN_DEG, max(lngs) + MARGIN_DEG, max(lats) + MARGIN_DEG)


def _accept(doc: dict[str, Any], cat: Category) -> bool:
    text = f"{doc.get('category_name') or ''} {doc.get('place_name') or ''}".lower()
    return any(m.lower() in text for m in cat.match)


async def _search_rect(query: str, rect: tuple[float, float, float, float], depth: int = 0) -> list[dict[str, Any]]:
    x1, y1, x2, y2 = rect
    params = {"query": query, "rect": f"{x1:.6f},{y1:.6f},{x2:.6f},{y2:.6f}", "size": PAGE_SIZE}
    first = await kakao.get(kakao.KEYWORD, {**params, "page": 1})
    total = int((first.get("meta") or {}).get("total_count") or 0)
    if total > PAGEABLE and depth < MAX_DEPTH:
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        parts = await asyncio.gather(*(_search_rect(query, r, depth + 1) for r in
                                       [(x1, y1, mx, my), (mx, y1, x2, my), (x1, my, mx, y2), (mx, my, x2, y2)]))
        return [d for part in parts for d in part]
    docs = list(first.get("documents") or [])
    pages = math.ceil(min(total, PAGEABLE) / PAGE_SIZE)
    if pages > 1:
        more = await asyncio.gather(*(kakao.get(kakao.KEYWORD, {**params, "page": p}) for p in range(2, pages + 1)))
        for d in more:
            docs += d.get("documents") or []
    return docs


async def find_places(cat: Category, rooms: list[Room]) -> list[dict[str, Any]]:
    """신촌·홍대권에서 해당 시설을 모두 찾는다 → [{id, name, lat, lng}] (이름·id 순, 중복 제거)."""
    docs = await _search_rect(cat.query, area_rect(rooms))
    seen: dict[str, dict[str, Any]] = {}
    for d in docs:
        pid = str(d.get("id") or f"{d.get('x')},{d.get('y')}")
        if pid in seen or not _accept(d, cat):
            continue
        try:
            seen[pid] = {"id": pid, "name": d.get("place_name") or cat.name, "lat": float(d["y"]), "lng": float(d["x"])}
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(seen.values(), key=lambda p: (p["name"], p["id"]))


def nearest(room: Room, places: list[dict[str, Any]]) -> tuple[float, dict[str, Any]] | None:
    """방에서 가장 가까운 시설 (직선 km, 시설). 거리가 같으면 이름·id 순."""
    best = None
    for p in places:
        km = haversine_km(room.lat, room.lng, p["lat"], p["lng"])
        k = (round(km, 6), p["name"], p["id"])
        if best is None or k < best[0]:
            best = (k, km, p)
    return (best[1], best[2]) if best else None
