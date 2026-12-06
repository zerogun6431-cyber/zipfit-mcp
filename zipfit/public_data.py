"""공공데이터포털 API (키: DATA_GO_KR_KEY, 일반 인증키 Decoding 값).

- 국토교통부 건축HUB 건축물대장정보: 표제부(getBrTitleInfo) → 주용도, 가구·세대 수, 사용승인일
- 국토교통부 전월세 실거래가: 연립다세대(RH), 단독·다가구(SH), 오피스텔(Offi) → 같은 동 비슷한 면적 시세
공공데이터(이용허락 제한 없음)라 월별 실거래 응답은 메모리에 12시간 캐시한다.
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
    return os.environ.get("DATA_GO_KR_KEY", "").strip()


def enabled() -> bool:
    return bool(key())


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "zipfit-mcp/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 (공공데이터포털 고정 주소)
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"data.go.kr {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}") from e


def _url(path: str, params: dict[str, Any]) -> str:
    return f"{BASE}/{path}?" + urllib.parse.urlencode({"serviceKey": key(), **params})


def _check_error_text(text: str) -> None:
    t = text.strip()
    if t.startswith("<") and ("SERVICE_KEY" in t or "<returnAuthMsg>" in t or "<cmmMsgHeader>" in t):
        msg = ET.fromstring(t).findtext(".//returnAuthMsg") or ET.fromstring(t).findtext(".//errMsg") or "인증 오류"
        raise RuntimeError(f"data.go.kr 인증 오류: {msg}")
    if t.startswith("Unauthorized") or t.startswith("API not found"):
        raise RuntimeError(f"data.go.kr 오류: {t[:80]}")


# ---------------- 건축물대장 ----------------

async def building_title(b_code: str, main_no: str, sub_no: str, mountain: bool) -> dict[str, Any] | None:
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


def _parse_rent_xml(text: str) -> list[dict[str, Any]]:
    _check_error_text(text)
    root = ET.fromstring(text)
    code = root.findtext(".//resultCode")
    if code and code not in ("00", "000"):
        raise RuntimeError(f"data.go.kr 결과 코드 {code}: {root.findtext('.//resultMsg')}")
    out = []
    for it in root.iter("item"):
        out.append({c.tag: (c.text or "").strip() for c in it})
    return out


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
    url = _url(RENT_APIS[kind], {"LAWD_CD": lawd, "DEAL_YMD": ym, "pageNo": 1, "numOfRows": 2000})
    text = await asyncio.to_thread(_fetch, url)
    deals = [d for d in (normalize_deal(r, kind) for r in _parse_rent_xml(text)) if d]
    _rent_cache[ck] = (time.time(), deals)
    return deals
