"""키 연결 점검 (GET /healthz?check=1).

카카오맵·공공데이터 API를 고정된 예시로 한 번씩 실제 호출해, 키가 통하는지와 응답을 코드가 제대로 읽는지
(파싱 결과, 실거래 응답의 필드 이름)를 보여 준다. 도구들은 오류가 나면 조용히 추정값으로 넘어가므로,
키를 넣은 뒤 원인을 확인할 때 쓴다.
카카오 응답은 요약값만 돌려주고 저장하지 않는다. 쿼터를 아끼려고 인스턴스마다 30초에 한 번만 실행한다.
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import date
from typing import Any

from . import kakao, public_data
from .market import months_back

SINCHON = (37.5552, 126.9369)       # 신촌역
YONSEI = (37.5598, 126.9368)        # 연세대 정문 부근 (도보 확인)
GWANGHWAMUN = (37.5710, 126.9768)   # 광화문역 (대중교통 확인)
TEST_ADDRESS = "서울 서대문구 연세로 50"  # 연세대학교 → 건축물대장 확인에도 사용
TEST_LAWD = "11440"                 # 마포구
MIN_INTERVAL_SEC = 30

_last_run = 0.0


def _scrub(msg: str) -> str:
    for k in (kakao.key(), public_data.key(), os.environ.get("DATA_GO_KR_KEY", "").strip()):
        if k:
            msg = msg.replace(k, "***")
    return msg[:300]


def _err(e: BaseException) -> dict[str, Any]:
    return {"ok": False, "error": _scrub(f"{type(e).__name__}: {e}")}


async def _kakao_call(path: str, params: dict[str, Any], parse) -> dict[str, Any]:
    try:
        d = await kakao.get(path, params)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    parsed = parse(d)
    out: dict[str, Any] = {"ok": parsed is not None, "parsed": parsed}
    if parsed is None:  # 형식이 다르면 무엇이 왔는지 보여 준다
        out["status"] = d.get("status")
        out["response_keys"] = sorted(d)
    return out


async def _check_kakao() -> dict[str, Any]:
    if not kakao.enabled():
        return {"kakao": {"ok": False, "error": "no_key"}}
    addr, kw, walk, transit = await asyncio.gather(
        _kakao_call(kakao.ADDRESS, {"query": TEST_ADDRESS, "size": 1}, kakao.parse_address),
        _kakao_call(kakao.KEYWORD, {"query": "신촌역", "x": SINCHON[1], "y": SINCHON[0], "sort": "accuracy", "size": 1},
                    lambda d: kakao.parse_keyword(d, "신촌역")),
        _kakao_call(kakao.WALK, kakao.route_params(SINCHON, YONSEI), kakao.parse_walk),
        _kakao_call(kakao.TRANSIT, kakao.route_params(SINCHON, GWANGHWAMUN), kakao.parse_transit),
    )
    return {"kakao_address": addr, "kakao_keyword": kw, "kakao_walk": walk, "kakao_transit": transit}


async def _check_building(addr: dict[str, Any] | None) -> dict[str, Any]:
    if not public_data.enabled():
        return {"ok": False, "error": "no_key"}
    if not addr:
        return {"ok": False, "error": "skipped: 카카오 주소 검색 결과가 필요해요"}
    try:
        b = await public_data._building_title(addr["b_code"], addr["main_no"], addr["sub_no"], addr["mountain"])  # 캐시 없이 실제 호출
    except Exception as e:  # noqa: BLE001
        return _err(e)
    return {"ok": b is not None, "parsed": b}


async def _check_rent(kind: str, ym: str) -> dict[str, Any]:
    url = public_data._url(public_data.RENT_APIS[kind], {"LAWD_CD": TEST_LAWD, "DEAL_YMD": ym, "pageNo": 1, "numOfRows": 10})
    try:
        rows, total = public_data._parse_rent_xml(await asyncio.to_thread(public_data._fetch, url))
    except Exception as e:  # noqa: BLE001
        return _err(e)
    deals = [d for d in (public_data.normalize_deal(r, kind) for r in rows) if d]
    return {"ok": bool(deals), "month": ym, "total": total, "normalized": f"{len(deals)}/{len(rows)}",
            "fields": sorted(rows[0]) if rows else [], "sample": deals[0] if deals else None}


async def run(today: date | None = None) -> tuple[int, dict[str, Any]]:
    """(HTTP 상태, 점검 결과)."""
    global _last_run
    now = time.time()
    if now - _last_run < MIN_INTERVAL_SEC:
        return 429, {"error": f"점검은 {MIN_INTERVAL_SEC}초에 한 번만 할 수 있어요. 잠시 후 다시 호출하세요."}
    _last_run = now
    out = await _check_kakao()
    addr = (out.get("kakao_address") or {}).get("parsed")
    if public_data.enabled():
        ym = months_back(today or date.today(), 2)[-1]  # 신고가 충분히 쌓인 두 달 전
        building, *rents = await asyncio.gather(_check_building(addr),
                                                *(_check_rent(k, ym) for k in public_data.RENT_APIS))
        out["building_title"] = building
        out.update({f"rent_{k}": r for k, r in zip(public_data.RENT_APIS, rents)})
    else:
        out["data_go_kr"] = {"ok": False, "error": "no_key"}
    return 200, {"all_ok": all(v.get("ok") for v in out.values()), **out}
