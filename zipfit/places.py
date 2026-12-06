"""장소 이름 → 좌표, 거리·소요 시간 추정.

신촌·홍대권 학교와 역은 사전에 넣어 두고, 사전에 없는 곳은 KAKAO_REST_API_KEY가 있을 때만
카카오 로컬 키워드 검색으로 찾는다. 소요 시간은 직선거리로 추정한 값이며 응답에 '추정'으로 표시한다.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass

KAKAO_KEY = os.environ.get("KAKAO_REST_API_KEY", "").strip()

# (위도, 경도) — 학교는 정문 부근, 역은 역 중심 부근의 대략적인 좌표
GAZETTEER: dict[str, tuple[float, float]] = {
    "연세대학교": (37.5598, 126.9368),
    "이화여자대학교": (37.5594, 126.9465),
    "서강대학교": (37.5512, 126.9404),
    "홍익대학교": (37.5508, 126.9252),
    "추계예술대학교": (37.5627, 126.9574),
    "신촌역": (37.5552, 126.9369),
    "신촌역(경의중앙선)": (37.5599, 126.9425),
    "홍대입구역": (37.5572, 126.9245),
    "이대역": (37.5567, 126.9460),
    "서강대역": (37.5520, 126.9355),
    "합정역": (37.5496, 126.9139),
    "상수역": (37.5477, 126.9229),
    "광흥창역": (37.5474, 126.9319),
    "아현역": (37.5573, 126.9563),
    "망원역": (37.5560, 126.9101),
    "가좌역": (37.5688, 126.9150),
    "공덕역": (37.5435, 126.9515),
    "디지털미디어시티역": (37.5770, 126.8990),
    "서울역": (37.5547, 126.9707),
    "시청역": (37.5657, 126.9769),
    "광화문역": (37.5710, 126.9768),
    "여의도역": (37.5216, 126.9242),
    "강남역": (37.4979, 127.0276),
    "서울대학교": (37.4602, 126.9520),
    "고려대학교": (37.5894, 127.0323),
    "성균관대학교": (37.5880, 126.9932),
    "한양대학교": (37.5572, 127.0453),
    "중앙대학교": (37.5050, 126.9572),
    "숭실대학교": (37.4963, 126.9575),
    "명지대학교": (37.5801, 126.9236),
    "경희대학교": (37.5967, 127.0526),
    "건국대학교": (37.5420, 127.0794),
}

ALIASES: dict[str, str] = {
    "연대": "연세대학교", "연세대": "연세대학교", "연세대신촌캠퍼스": "연세대학교", "세브란스": "연세대학교",
    "이대": "이화여자대학교", "이화여대": "이화여자대학교", "이화여자대": "이화여자대학교",
    "서강대": "서강대학교", "홍대": "홍익대학교", "홍익대": "홍익대학교",
    "추계예대": "추계예술대학교", "신촌": "신촌역", "홍대입구": "홍대입구역", "홍대역": "홍대입구역",
    "이대역": "이대역", "합정": "합정역", "상수": "상수역", "망원": "망원역", "공덕": "공덕역",
    "dmc": "디지털미디어시티역", "상암": "디지털미디어시티역", "여의도": "여의도역", "광화문": "광화문역",
    "시청": "시청역", "강남": "강남역", "서울대": "서울대학교", "고려대": "고려대학교", "고대": "고려대학교",
    "성균관대": "성균관대학교", "성대": "성균관대학교", "한양대": "한양대학교", "중앙대": "중앙대학교",
    "숭실대": "숭실대학교", "명지대": "명지대학교", "경희대": "경희대학교", "건국대": "건국대학교", "건대": "건국대학교",
}

ROUTE_FACTOR = 1.4      # 직선거리 → 실제 걷는 길 (데이터의 신촌역 도보 분과 맞춰 정함)
WALK_KMH = 4.5
TRANSIT_KMH = 30.0      # 지하철·버스 평균 이동 속도(정차 포함)
TRANSIT_OVERHEAD_MIN = 13  # 역까지 걷기 + 기다리기 + 내려서 걷기


@dataclass
class Place:
    name: str
    lat: float
    lng: float
    source: str  # gazetteer / dong / kakao


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def walk_minutes(km: float) -> int:
    return max(1, int(round(km * ROUTE_FACTOR / WALK_KMH * 60)))


def transit_minutes(km: float) -> int:
    return int(round(TRANSIT_OVERHEAD_MIN + km * ROUTE_FACTOR / TRANSIT_KMH * 60))


def commute(km: float) -> dict:
    """도보로 25분 이내면 걷는 것으로, 넘으면 대중교통으로 본다."""
    w = walk_minutes(km)
    if w <= 25:
        return {"mode": "도보", "minutes": w, "text": f"도보 약 {w}분"}
    t = transit_minutes(km)
    return {"mode": "대중교통", "minutes": t, "text": f"대중교통 약 {t}분"}


def _norm(s: str) -> str:
    return re.sub(r"[\s·()\-]", "", s).lower()


def lookup_offline(query: str) -> Place | None:
    q = _norm(query)
    if not q:
        return None
    for name, (lat, lng) in GAZETTEER.items():
        if _norm(name) == q:
            return Place(name, lat, lng, "gazetteer")
    if q in ALIASES:
        name = ALIASES[q]
        return Place(name, *GAZETTEER[name], "gazetteer")
    for alias, name in sorted(ALIASES.items(), key=lambda kv: -len(kv[0])):
        if q.startswith(alias):
            return Place(name, *GAZETTEER[name], "gazetteer")
    for name, (lat, lng) in GAZETTEER.items():
        n = _norm(name)
        if q.startswith(n) or (len(q) >= 3 and n.startswith(q)):
            return Place(name, lat, lng, "gazetteer")
    return None


def _kakao_keyword(query: str) -> Place | None:
    url = "https://dapi.kakao.com/v2/local/search/keyword.json?" + urllib.parse.urlencode(
        {"query": query, "x": "126.9369", "y": "37.5552", "sort": "accuracy", "size": 1})
    req = urllib.request.Request(url, headers={"Authorization": f"KakaoAK {KAKAO_KEY}"})
    with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
        docs = json.loads(r.read().decode("utf-8")).get("documents", [])
    if not docs:
        return None
    d = docs[0]
    return Place(d.get("place_name") or query, float(d["y"]), float(d["x"]), "kakao")


async def resolve(query: str, dong_centroids: dict[str, tuple[float, float]]) -> Place | None:
    p = lookup_offline(query)
    if p:
        return p
    q = _norm(query)
    for dong, (lat, lng) in dong_centroids.items():
        if _norm(dong) == q or _norm(dong).removesuffix("동") == q:
            return Place(dong, lat, lng, "dong")
    if KAKAO_KEY:
        try:
            return await asyncio.to_thread(_kakao_keyword, query)
        except Exception:  # noqa: BLE001
            return None
    return None


def known_places() -> list[str]:
    return list(GAZETTEER.keys())
