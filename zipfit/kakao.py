"""카카오맵 REST API (키: KAKAO_REST_API_KEY).

- 키워드로 장소 검색 / 주소로 좌표 변환: 사전에 없는 장소, 계약할 집 주소 → 법정동 코드·지번
- 도보 경로 / 대중교통 경로: 추천한 방에서 학교까지 실제 소요 시간
카카오맵 API 정책상 응답을 저장·캐시하지 않고 요청마다 실시간으로 조회한 뒤 버린다.
연결 자체가 안 되면(망 차단·시간 초과) 1분 동안은 부르지 않고 바로 실패 → 각 기능이 추정값·안내로 빨리 답한다.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = "https://dapi.kakao.com"
TIMEOUT = float(os.environ.get("KAKAO_TIMEOUT_SEC", "6"))
DOWN_SEC = 60.0      # 연결 실패 뒤 부르지 않고 건너뛰는 시간
_down_until = 0.0


def key() -> str:
    return os.environ.get("KAKAO_REST_API_KEY", "").strip()


def enabled() -> bool:
    return bool(key())


def _get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    global _down_until
    if time.monotonic() < _down_until:
        raise RuntimeError("kakao 연결 안 됨(잠시 건너뜀)")
    url = BASE + path + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(url, headers={"Authorization": f"KakaoAK {key()}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (고정된 카카오 API 주소)
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")[:200]
        raise RuntimeError(f"kakao {e.code}: {body}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:   # 망 차단·시간 초과: 1분 동안 건너뛴다
        _down_until = time.monotonic() + DOWN_SEC
        raise RuntimeError(f"kakao 연결 실패: {type(e).__name__}") from e


async def get(path: str, params: dict[str, Any]) -> dict[str, Any]:
    return await asyncio.to_thread(_get, path, params)


WALK = "/v2/routing/walk"
TRANSIT = "/v2/routing/publictraffic"
ADDRESS = "/v2/local/search/address.json"
KEYWORD = "/v2/local/search/keyword.json"
COORD2ADDRESS = "/v2/local/geo/coord2address.json"


def route_params(start: tuple[float, float], end: tuple[float, float]) -> dict[str, Any]:
    """(lat, lng) 두 점 → 카카오 경로 API 파라미터(x=경도, y=위도)."""
    return {"start_x": start[1], "start_y": start[0], "end_x": end[1], "end_y": end[0]}


def parse_keyword(d: dict[str, Any], query: str) -> dict | None:
    docs = d.get("documents") or []
    if not docs:
        return None
    p = docs[0]
    return {"name": p.get("place_name") or query, "lat": float(p["y"]), "lng": float(p["x"]),
            "address": p.get("road_address_name") or p.get("address_name")}


def parse_address(d: dict[str, Any]) -> dict | None:
    docs = d.get("documents") or []
    if not docs:
        return None
    doc = docs[0]
    a = doc.get("address") or {}
    if not a.get("b_code"):
        return None
    return {"address_name": a.get("address_name") or doc.get("address_name"), "b_code": a["b_code"],
            "main_no": a.get("main_address_no") or "0", "sub_no": a.get("sub_address_no") or "0",
            "mountain": a.get("mountain_yn") == "Y", "lat": float(doc["y"]), "lng": float(doc["x"])}


def parse_coord2address(d: dict[str, Any]) -> dict | None:
    """좌표 → 주소 응답: {documents: [{address: {address_name, ...}, road_address: {address_name, building_name} | null}]}."""
    docs = d.get("documents") or []
    if not docs:
        return None
    a = docs[0].get("address") or {}
    ra = docs[0].get("road_address") or {}
    if not a.get("address_name"):
        return None
    return {"jibun": a["address_name"], "road": ra.get("address_name") or None,
            "building_name": (ra.get("building_name") or "").strip() or None}


def parse_walk(d: dict[str, Any]) -> dict | None:
    """도보 응답: {status, route: {properties: {totalTime(초), totalDistance(m)}, legs}}."""
    if d.get("status") != "OK" or not d.get("route"):
        return None
    p = d["route"].get("properties") or {}
    return {"minutes": max(1, round((p.get("totalTime") or 0) / 60)), "meters": p.get("totalDistance")}


def parse_transit(d: dict[str, Any]) -> dict | None:
    """대중교통 응답: {status, routes: [{properties: {totalTime(초), transfers, fare: {value}}, steps}]}."""
    routes = d.get("routes") or []
    if d.get("status") != "OK" or not routes:
        return None
    best = min(routes, key=lambda r: (r.get("properties") or {}).get("totalTime") or 10 ** 9)
    p = best.get("properties") or {}
    walk_sec = sum((s.get("properties") or {}).get("time") or 0 for s in best.get("steps") or []
                   if (s.get("properties") or {}).get("type") == "WALKING")
    fare = p.get("fare") or {}
    return {"minutes": max(1, round((p.get("totalTime") or 0) / 60)), "transfers": p.get("transfers"),
            "fare_won": fare.get("value") if isinstance(fare, dict) else fare,
            "walk_minutes": round(walk_sec / 60), "meters": p.get("totalDistance")}


async def keyword(query: str, x: float = 126.9369, y: float = 37.5552) -> dict | None:
    """키워드로 장소 검색 → 첫 결과 {name, lat, lng, address}."""
    return parse_keyword(await get(KEYWORD, {"query": query, "x": x, "y": y, "sort": "accuracy", "size": 1}), query)


async def address(query: str) -> dict | None:
    """주소로 좌표 변환 → 지번 주소 정보(b_code 10자리, 본번·부번, 산 여부)."""
    return parse_address(await get(ADDRESS, {"query": query, "size": 1}))


async def coord2address(lat: float, lng: float) -> dict | None:
    """좌표 → 지번·도로명 주소 {jibun, road, building_name}."""
    return parse_coord2address(await get(COORD2ADDRESS, {"x": lng, "y": lat}))


async def walk(start: tuple[float, float], end: tuple[float, float]) -> dict | None:
    """도보 경로 (start/end = (lat, lng)) → {minutes, meters}."""
    return parse_walk(await get(WALK, route_params(start, end)))


async def transit(start: tuple[float, float], end: tuple[float, float]) -> dict | None:
    """대중교통 경로 → 가장 빠른 경로 {minutes, transfers, fare_won, walk_minutes, meters}."""
    return parse_transit(await get(TRANSIT, route_params(start, end)))


async def trip(start: tuple[float, float], end: tuple[float, float], walk_limit_min: int = 20) -> dict | None:
    """걸어서 walk_limit_min분 이내면 도보, 아니면 대중교통 결과를 돌려준다. 실패하면 None."""
    try:
        w = await walk(start, end)
    except Exception:  # noqa: BLE001
        w = None
    if w and w["minutes"] <= walk_limit_min:
        return {"mode": "도보", "minutes": w["minutes"], "text": f"도보 {w['minutes']}분", "source": "kakao"}
    try:
        t = await transit(start, end)
    except Exception:  # noqa: BLE001
        t = None
    if t:
        extra = []
        if t.get("transfers") is not None:
            extra.append("환승 없음" if t["transfers"] == 0 else f"환승 {t['transfers']}회")
        if t.get("fare_won"):
            extra.append(f"{int(t['fare_won']):,}원")
        text = f"대중교통 {t['minutes']}분" + (f"({', '.join(extra)})" if extra else "")
        return {"mode": "대중교통", "minutes": t["minutes"], "text": text, "source": "kakao",
                "transfers": t.get("transfers"), "fare_won": t.get("fare_won")}
    if w:
        return {"mode": "도보", "minutes": w["minutes"], "text": f"도보 {w['minutes']}분", "source": "kakao"}
    return None
