"""공공데이터포털 API (키: DATA_GO_KR_KEY, 일반 인증키 Decoding 값).

- 국토교통부 건축HUB 건축물대장정보: 표제부(getBrTitleInfo) → 주용도, 가구·세대 수, 사용승인일
- 국토교통부 전월세 실거래가: 연립다세대(RH), 단독·다가구(SH), 오피스텔(Offi) → 같은 동 비슷한 면적 시세
공공데이터(이용허락 제한 없음)라 월별 실거래·건축물대장 응답은 메모리에 12시간 캐시한다.
포털 서버가 가끔 503(SERVICETIMEOUT_ERROR)이나 빈 응답을 주므로 잠깐 쉬었다가 몇 번 다시 묻는다.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

BASE = "https://apis.data.go.kr/1613000"
TIMEOUT = float(os.environ.get("DATA_GO_KR_TIMEOUT_SEC", "10"))
CACHE_TTL = 12 * 3600
PAGE_ROWS = 1000   # 한 번에 받을 거래 수. totalCount가 더 크면 다음 쪽을 이어 받는다
MAX_PAGES = 5
RETRIES = 3        # 일시 오류(5xx·연결 실패·빈 응답)일 때 시도 횟수
RETRY_WAIT = 0.6   # 첫 재시도 전 대기(초), 다음은 두 배
RETRY_BUDGET = 15.0  # 한 요청에 재시도까지 쓰는 최대 시간(초)
TRANSIENT_CODES = {"01", "04", "05", "99"}  # 포털 returnReasonCode: 앱 오류·HTTP 오류·서비스 타임아웃·알 수 없음


class TransientError(RuntimeError):
    """포털 서버가 잠시 응답하지 않는 오류(다시 물으면 될 수 있음)."""


class Unreachable(TransientError):
    """연결 자체가 안 됨(망 차단·시간 초과). 다시 묻지 않고 DOWN_SEC 동안 건너뛴다."""


DOWN_SEC = 60.0
_down_until = 0.0

RENT_APIS = {
    "연립다세대": "RTMSDataSvcRHRent/getRTMSDataSvcRHRent",
    "단독다가구": "RTMSDataSvcSHRent/getRTMSDataSvcSHRent",
    "오피스텔": "RTMSDataSvcOffiRent/getRTMSDataSvcOffiRent",
}

# 신촌·홍대권 법정동 → 시군구 코드(LAWD_CD)
DONG_LAWD = {
    **{d: "11410" for d in ["연희동", "창천동", "대현동", "대신동", "신촌동", "봉원동", "북아현동", "충현동",
                            "남가좌동", "북가좌동", "홍은동", "홍제동", "합동", "미근동", "냉천동", "천연동"]},
    **{d: "11440" for d in ["노고산동", "대흥동", "염리동", "신수동", "창전동", "서교동", "동교동", "연남동",
                            "상수동", "합정동", "망원동", "성산동", "아현동", "공덕동", "도화동", "용강동",
                            "현석동", "구수동", "하중동", "당인동", "상암동", "중동", "신공덕동", "마포동", "토정동"]},
}
LAWD_NAME = {"11410": "서대문구", "11440": "마포구"}


def key() -> str:
    """일반 인증키(Decoding). Encoding 키(%2B 등 포함)를 넣었으면 풀어서 쓴다(그대로 쓰면 두 번 인코딩돼 '등록되지 않은 서비스키')."""
    k = os.environ.get("DATA_GO_KR_KEY", "").strip()
    return urllib.parse.unquote(k) if "%" in k else k


def enabled() -> bool:
    return bool(key())


def _fetch_once(url: str) -> str:
    global _down_until
    if time.monotonic() < _down_until:
        raise Unreachable("data.go.kr 연결 안 됨(잠시 건너뜀)")
    req = urllib.request.Request(url, headers={"User-Agent": "zipfit-mcp/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (공공데이터포털 고정 주소)
            text = r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        _check_error_text(body)  # 키 오류는 HTTP 403 + XML 본문으로 온다 → '등록되지 않은 서비스키' 같은 문구로
        if e.code >= 500:
            raise TransientError(f"data.go.kr {e.code}") from e
        raise RuntimeError(f"data.go.kr {e.code}: {body[:200]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        _down_until = time.monotonic() + DOWN_SEC
        raise Unreachable(f"data.go.kr 연결 실패: {type(e).__name__}") from e
    if not text.strip():
        raise TransientError("data.go.kr 빈 응답")
    _check_error_text(text)
    return text


def _fetch(url: str) -> str:
    """일시 오류면 잠깐 쉬었다가 다시 묻는다(최대 RETRIES번, RETRY_BUDGET초 안에서)."""
    start, wait = time.monotonic(), RETRY_WAIT
    for attempt in range(1, RETRIES + 1):
        try:
            return _fetch_once(url)
        except Unreachable:
            raise
        except TransientError:
            if attempt == RETRIES or time.monotonic() - start + wait > RETRY_BUDGET:
                raise
            time.sleep(wait)
            wait *= 2
    raise TransientError("data.go.kr 응답 없음")  # pragma: no cover


def _url(path: str, params: dict[str, Any]) -> str:
    return f"{BASE}/{path}?" + urllib.parse.urlencode({"serviceKey": key(), **params})


def _gateway_error(text: str) -> tuple[str, str] | None:
    """포털 공통 오류 응답(XML 또는 _type=json일 때 JSON) → (사유 코드, 문구). 정상 응답이면 None."""
    t = text.strip()
    if t.startswith("<") and ("<cmmMsgHeader>" in t or "<returnAuthMsg>" in t or "SERVICE_KEY" in t):
        try:
            root = ET.fromstring(t)
        except ET.ParseError:
            return "99", t[:80]
        return ((root.findtext(".//returnReasonCode") or "").strip(),
                (root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg") or "인증 오류").strip())
    if t.startswith("{") and "OpenAPI_ServiceResponse" in t:
        try:
            h = (json.loads(t).get("OpenAPI_ServiceResponse") or {}).get("cmmMsgHeader") or {}
        except ValueError:
            return "99", t[:80]
        return str(h.get("returnReasonCode") or "").strip(), str(h.get("returnAuthMsg") or h.get("errMsg") or "오류")
    return None


def _check_error_text(text: str) -> None:
    err = _gateway_error(text)
    if err:
        code, msg = err
        if code in TRANSIENT_CODES:
            raise TransientError(f"data.go.kr 일시 오류: {msg}")
        raise RuntimeError(f"data.go.kr 인증 오류: {msg}")
    t = text.strip()
    if t.startswith("Unauthorized") or t.startswith("API not found"):
        raise RuntimeError(f"data.go.kr 오류: {t[:80]}")


# ---------------- 건축물대장 ----------------

_building_cache: dict[tuple[str, ...], tuple[float, dict[str, Any] | None]] = {}


async def building_title(b_code: str, main_no: str, sub_no: str, mountain: bool) -> dict[str, Any] | None:
    ck = (b_code, str(main_no or "0"), str(sub_no or "0"), "1" if mountain else "0")
    hit = _building_cache.get(ck)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    out = await _building_title(b_code, main_no, sub_no, mountain)
    _building_cache[ck] = (time.time(), out)
    return out


async def _building_title(b_code: str, main_no: str, sub_no: str, mountain: bool) -> dict[str, Any] | None:
    params = {"sigunguCd": b_code[:5], "bjdongCd": b_code[5:10], "platGbCd": "1" if mountain else "0",
              "bun": str(main_no or "0").zfill(4), "ji": str(sub_no or "0").zfill(4),
              "_type": "json", "numOfRows": 20, "pageNo": 1}
    text = await asyncio.to_thread(_fetch, _url("BldRgstHubService/getBrTitleInfo", params))
    _check_error_text(text)
    data = json.loads(text)
    body = (data.get("response") or {}).get("body") or {}
    items = (body.get("items") or {}) if isinstance(body.get("items"), dict) else {}
    rows = items.get("item") or []
    if isinstance(rows, dict):
        rows = [rows]
    if not rows:
        return None

    def area(r: dict) -> float:
        try:
            return float(r.get("totArea") or 0)
        except ValueError:
            return 0.0

    main = sorted(rows, key=lambda r: (0 if "주" in str(r.get("mainAtchGbCdNm") or "주") else 1, -area(r)))[0]

    def num(v: Any) -> int | None:
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None

    apr = str(main.get("useAprDay") or "").strip()
    return {
        "address": main.get("platPlc") or main.get("newPlatPlc"),
        "road_address": main.get("newPlatPlc"),
        "building_name": (main.get("bldNm") or "").strip() or None,
        "main_purpose": main.get("mainPurpsCdNm"),
        "etc_purpose": (main.get("etcPurps") or "").strip() or None,
        "register_kind": main.get("regstrKindCdNm"),
        "households": num(main.get("hhldCnt")),
        "families": num(main.get("fmlyCnt")),
        "units": num(main.get("hoCnt")),
        "floors_above": num(main.get("grndFlrCnt")),
        "floors_below": num(main.get("ugrndFlrCnt")),
        "use_approval": f"{apr[:4]}-{apr[4:6]}-{apr[6:8]}" if len(apr) == 8 else None,
        "buildings_on_lot": len(rows),
    }


# ---------------- 전월세 실거래 ----------------

_rent_cache: dict[tuple[str, str, str], tuple[float, list[dict[str, Any]]]] = {}


def _parse_rent_xml(text: str) -> tuple[list[dict[str, Any]], int | None]:
    """실거래 XML → (거래 목록, totalCount)."""
    _check_error_text(text)
    root = ET.fromstring(text)
    code = root.findtext(".//resultCode")
    if code and code not in ("00", "000"):
        raise RuntimeError(f"data.go.kr 결과 코드 {code}: {root.findtext('.//resultMsg')}")
    out = []
    for it in root.iter("item"):
        out.append({c.tag: (c.text or "").strip() for c in it})
    total = (root.findtext(".//totalCount") or "").strip()
    return out, int(total) if total.isdigit() else None


def _num(v: Any) -> float | None:
    if v in (None, ""):
        return None
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def normalize_deal(raw: dict[str, Any], kind: str) -> dict[str, Any] | None:
    dep = _num(raw.get("deposit") or raw.get("보증금액"))
    rent = _num(raw.get("monthlyRent") or raw.get("월세금액"))
    area = _num(raw.get("excluUseAr") or raw.get("전용면적") or raw.get("totalFloorAr") or raw.get("계약면적"))
    if dep is None or rent is None:
        return None
    y, m, d = (raw.get("dealYear") or raw.get("년")), (raw.get("dealMonth") or raw.get("월")), (raw.get("dealDay") or raw.get("일"))
    date = f"{y}-{str(m).zfill(2)}-{str(d).zfill(2)}" if y and m and d else None
    return {"kind": kind, "dong": (raw.get("umdNm") or raw.get("법정동") or "").strip(), "deposit": int(dep),
            "rent": int(rent), "area": area, "floor": raw.get("floor") or raw.get("층"), "date": date,
            "build_year": raw.get("buildYear") or raw.get("건축년도"),
            "contract_type": raw.get("contractType") or raw.get("계약구분")}


async def rent_deals(kind: str, lawd: str, ym: str) -> list[dict[str, Any]]:
    ck = (kind, lawd, ym)
    hit = _rent_cache.get(ck)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    raw: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        url = _url(RENT_APIS[kind], {"LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": page, "numOfRows": PAGE_ROWS})
        rows, total = _parse_rent_xml(await asyncio.to_thread(_fetch, url))
        raw += rows
        if not rows or total is None or len(raw) >= total:
            break
    deals = [d for d in (normalize_deal(r, kind) for r in raw) if d]
    _rent_cache[ck] = (time.time(), deals)
    return deals
