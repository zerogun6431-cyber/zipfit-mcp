"""주변 전월세 실거래와 비교해 이 방 가격이 적당한지 알려 준다.

같은 동·비슷한 면적(±35%)·같은 거래 유형(월세/전세)의 최근 실거래를 모아 중앙값과 비교한다.
보증금이 다른 월세끼리는 '환산 월세 = 월세 + 보증금 × 연 6% ÷ 12'로 맞춰 비교한다(추정치).
실거래 신고는 계약 후 30일 안에 하므로 최근 한두 달은 건수가 적게 잡힌다.
"""
from __future__ import annotations

import asyncio
import os
import re
from datetime import date
from statistics import median
from typing import Any

from . import public_data
from .rooms import Room
from .search import money

CONVERSION_RATE = float(os.environ.get("RENT_CONVERSION_RATE", "0.06"))
AREA_BAND = 0.35
MIN_DEALS = 5


def months_back(today: date, n: int) -> list[str]:
    out, y, m = [], today.year, today.month
    for _ in range(n):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        out.append(f"{y}{m:02d}")
    return out


def area_m2(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"([\d.]+)\s*㎡", text)
    return float(m.group(1)) if m else None


def monthly_equiv(deposit: float, rent: float) -> float:
    return rent + deposit * CONVERSION_RATE / 12


def _pct_rank(values: list[float], v: float) -> int:
    below = sum(1 for x in values if x < v)
    return round(100 * below / len(values)) if values else 50


async def compare(*, room: Room | None, dong: str | None, area: float | None, deposit: int | None,
                  rent: int | None, deal: str | None, months: int = 6, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    if room is not None:
        dong, deposit, rent, deal = room.dong, room.deposit, room.rent, room.deal
        area = area or area_m2(room.area_text)
    if not public_data.enabled():
        return {"ok": False, "error": "no_key",
                "display_text": "실거래가 비교는 공공데이터포털 키(DATA_GO_KR_KEY)를 연결하면 쓸 수 있어요."}
    if not dong or deposit is None:
        return {"ok": False, "error": "need_input", "display_text": "매물 번호나 동·보증금·월세를 알려 주세요."}
    lawd = public_data.DONG_LAWD.get(dong)
    if not lawd:
        return {"ok": False, "error": "dong_not_supported",
                "display_text": f"{dong}은 아직 시세 비교 지역(서대문구·마포구)이 아니에요."}
    deal = deal or ("전세" if not rent else "월세")
    yms = months_back(today, months)
    tasks = [public_data.rent_deals(k, lawd, ym) for k in public_data.RENT_APIS for ym in yms]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    errors = [r for r in results if isinstance(r, Exception)]
    deals = [d for r in results if isinstance(r, list) for d in r]
    if not deals and errors:
        if all(isinstance(e, public_data.TransientError) for e in errors):
            return {"ok": False, "error": "api_busy",
                    "display_text": "실거래가 서버(국토교통부·공공데이터포털)가 잠시 응답하지 않아요. 잠시 뒤 다시 물어봐 주세요."}
        return {"ok": False, "error": "api_error", "display_text": f"실거래가를 불러오지 못했어요: {errors[0]}"}

    def match(d: dict, same_dong: bool) -> bool:
        if same_dong and d["dong"] != dong:
            return False
        if (deal == "전세") != (d["rent"] == 0):
            return False
        if area and d.get("area"):
            return abs(d["area"] - area) <= max(AREA_BAND * area, 5)
        return not area
    scope = f"{dong}"
    comps = [d for d in deals if match(d, True)]
    if len(comps) < MIN_DEALS:
        comps = [d for d in deals if match(d, False)]
        scope = f"{public_data.LAWD_NAME.get(lawd, '같은 구')} 전체"
    if not comps:
        return {"ok": True, "count": 0, "display_text": f"최근 {months}개월 {scope}에 비슷한 {deal} 실거래가 없어 비교하기 어려워요."}

    period = f"{yms[-1][:4]}.{yms[-1][4:]}~{yms[0][:4]}.{yms[0][4:]}"
    area_txt = f"{area:g}㎡ 안팎" if area else "모든 면적"
    if deal == "전세":
        deps = sorted(d["deposit"] for d in comps)
        med = median(deps)
        diff = deposit - med
        rank = _pct_rank(deps, deposit)
        verdict = "비슷한 편" if abs(diff) <= med * 0.1 else ("비싼 편" if diff > 0 else "싼 편")
        head = (f"{scope} {area_txt} 전세 실거래 {len(comps)}건({period}) 중앙값은 {money(med)}이에요. "
                f"이 방 {money(deposit)}은 {verdict}이에요(낮은 순으로 {rank}% 위치).")
        mine_val, med_val = deposit, med
    else:
        eq = sorted(monthly_equiv(d["deposit"], d["rent"]) for d in comps)
        mine = monthly_equiv(deposit, rent or 0)
        med = median(eq)
        diff = mine - med
        rank = _pct_rank(eq, mine)
        med_dep = median(d["deposit"] for d in comps)
        med_rent = median(d["rent"] for d in comps)
        verdict = "비슷한 편" if abs(diff) <= 3 else ("비싼 편" if diff > 0 else "싼 편")
        gap = "거의 같아요" if abs(diff) < 1 else f"매달 약 {abs(diff):.0f}만원 {'높아요' if diff > 0 else '낮아요'}"
        head = (f"{scope} {area_txt} 월세 실거래 {len(comps)}건({period}) 중앙값은 보증금 {money(med_dep)} / 월세 {money(med_rent)}이에요. "
                f"이 방은 {verdict}이에요. 보증금 차이를 맞춰 비교하면 중앙값보다 {gap}(낮은 순으로 {rank}% 위치).")
        mine_val, med_val = round(mine, 1), round(med, 1)
    recent = sorted(comps, key=lambda d: d.get("date") or "", reverse=True)[:3]
    lines = [head, "최근 거래 예시:"]
    for d in recent:
        price = f"전세 {money(d['deposit'])}" if d["rent"] == 0 else f"보증금 {money(d['deposit'])} / 월세 {money(d['rent'])}"
        lines.append(f"- {d.get('date') or ''} {d['kind']} {d.get('area') or '?'}㎡ {d.get('floor') or '?'}층 · {price}")
    lines.append("(국토교통부 실거래가 기준 · 관리비 제외 · 최근 1~2개월은 신고가 덜 반영돼요)")
    return {"ok": True, "count": len(comps), "scope": scope, "deal": deal, "period": period,
            "this_value": mine_val, "median_value": med_val, "rank_pct": rank, "verdict": verdict,
            "median_deposit": None if deal == "전세" else med_dep, "median_rent": None if deal == "전세" else med_rent,
            "recent": recent, "errors": [str(e) for e in errors[:2]], "display_text": "\n".join(lines)}
