"""1단계 방 찾기: 조건 필터 → 정해진 점수식으로 순위 → 카톡에 바로 보여 줄 문장.

같은 조건이면 항상 같은 결과가 나오도록 무작위 요소 없이 계산하고, 동점이면 월 고정비·매물ID 순으로 정한다.
"""
from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncio

from . import kakao
from .places import Place, commute, haversine_km, resolve
from .rooms import FACILITY_KINDS, Room, RoomStore

WEB_APP_URL = os.environ.get("ZIPFIT_WEB_URL", "https://zipfit-sigma.vercel.app/app")
KEY_OPTIONS = ["에어컨", "냉장고", "세탁기", "침대", "책상", "옷장", "인덕션", "가스레인지", "전자레인지"]
DEFAULT_FACILITIES = ["편의점", "지하철역", "버스정류장"]
STALE_DAYS = 30
DEPOSIT_MONTHLY_RATE = 0.004  # 순위 계산용: 보증금 1,000만원 ≈ 매달 4만원(연 4.8%)의 부담으로 본다

WEIGHTS = {
    "균형": {"cost": 0.35, "dist": 0.30, "life": 0.15, "cond": 0.20},
    "가격": {"cost": 0.55, "dist": 0.20, "life": 0.10, "cond": 0.15},
    "거리": {"cost": 0.20, "dist": 0.55, "life": 0.10, "cond": 0.15},
    "생활": {"cost": 0.25, "dist": 0.20, "life": 0.35, "cond": 0.20},
}
FOCUS_ALIASES = {"통학": "거리", "가까움": "거리", "저렴": "가격", "돈": "가격", "편의": "생활", "주변": "생활"}


def money(manwon: int | float | None) -> str:
    """만원 단위 숫자 → '500만원', '1억 2,000만원', '9억원'."""
    if manwon is None:
        return "확인 필요"
    v = int(round(manwon))
    eok, rest = divmod(abs(v), 10000)
    sign = "-" if v < 0 else ""
    if eok == 0:
        return f"{sign}{rest:,}만원"
    return f"{sign}{eok}억원" if rest == 0 else f"{sign}{eok}억 {rest:,}만원"


def map_link(place: Place | None, ids: list[str], rooms: list[Room], radius: int | None = None) -> str:
    if place is None and rooms:
        lat, lng, name = rooms[0].lat, rooms[0].lng, rooms[0].dong
    elif place is not None:
        lat, lng, name = place.lat, place.lng, place.name
    else:
        return WEB_APP_URL
    if radius is None:
        far = max((haversine_km(lat, lng, r.lat, r.lng) for r in rooms), default=0.5)
        radius = int(min(3000, max(300, round(far * 1000 / 100 + 1) * 100)))
    q = {"lat": f"{lat:.6f}", "lng": f"{lng:.6f}", "r": str(radius), "ids": ",".join(ids), "place": name}
    return WEB_APP_URL + "?" + urllib.parse.urlencode(q, safe=",")


def is_duplicate(a: Room, b: Room) -> bool:
    return (a.dong == b.dong and a.structure == b.structure and a.deposit == b.deposit and a.rent == b.rent
            and a.maint == b.maint and a.floor_text == b.floor_text
            and haversine_km(a.lat, a.lng, b.lat, b.lng) < 0.05)


def _option_score(r: Room) -> float:
    have = sum(1 for o in KEY_OPTIONS if o in r.options)
    return have / len(KEY_OPTIONS)


def _minmax(values: list[float], v: float, invert: bool) -> float:
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return 1.0
    x = (v - lo) / (hi - lo)
    return 1 - x if invert else x


@dataclass
class Candidate:
    room: Room
    km: float | None
    trip: dict | None
    life_min: float
    cond: float
    score: float = 0.0
    parts: dict | None = None


def _life_minutes(r: Room, kinds: list[str]) -> float:
    vals = [r.facilities[k] for k in kinds if k in r.facilities]
    return sum(vals) / len(vals) if vals else 10.0


def _cond(r: Room) -> float:
    s = 0.6 * _option_score(r)
    if r.pyeong:
        s += 0.25 * min(1.0, max(0.0, (r.pyeong - 4) / 8))
    if "분리형" in r.structure:
        s += 0.10
    if "복층" in r.structure:
        s += 0.05
    if r.semi_basement:
        s -= 0.25
    if r.rooftop:
        s -= 0.15
    return s


def cautions(r: Room, today: date) -> list[str]:
    out = []
    if r.maint is None:
        out.append("관리비 금액이 없어요. 중개사에게 꼭 물어보세요")
    elif not r.maint_includes:
        out.append("관리비에 무엇이 포함되는지 정보가 없어요")
    if r.semi_basement:
        out.append("반지하예요(습기·채광·침수 확인)")
    if r.rooftop:
        out.append("옥탑방이에요(여름 더위·겨울 난방비 확인)")
    if r.move_in_note:
        out.append(f"입주일: {r.move_in_note}")
    if r.registered and (today - r.registered).days > STALE_DAYS:
        out.append(f"등록한 지 {(today - r.registered).days}일 지났어요. 아직 계약 가능한지 먼저 확인하세요")
    if r.deal == "전세" or r.deposit >= 5000:
        out.append(f"보증금이 {money(r.deposit)}이라 계약 전 점검이 꼭 필요해요")
    return out


def _reasons(c: Candidate, pool: list[Candidate], place: Place | None, life_kinds: list[str]) -> list[str]:
    r, out = c.room, []
    costs = sorted(x.room.monthly_fixed for x in pool)
    if r.monthly_fixed <= costs[len(costs) // 3]:
        out.append(f"월 고정비 {money(r.monthly_fixed)}으로 후보 중 저렴한 편")
    if c.trip and place and c.parts and c.parts.get("dist", 0) >= 0.7:
        out.append(f"후보 중 {place.name}에 가까운 편")
    near =[f"{k} {r.facilities[k]}분" for k in life_kinds if k in r.facilities and r.facilities[k] <= 3]
    if near:
        out.append("가까운 시설: " + ", ".join(near[:3]))
    if "분리형" in r.structure:
        out.append("주방이 분리된 구조")
    if r.pyeong and r.pyeong >= 8:
        out.append(f"{r.pyeong:g}평으로 넓은 편")
    have = [o for o in ("침대", "책상", "옷장") if o in r.options]
    if len(have) == 3:
        out.append("침대·책상·옷장 기본 제공")
    return out[:3]


async def search_rooms(store: RoomStore, *, place: str | None, max_deposit: int | None, max_monthly: int | None,
                       deal: str | None, structures: list[str] | None, must_options: list[str] | None,
                       max_trip_min: int | None, move_in_by: str | None, include_semi_basement: bool,
                       include_rooftop: bool, facilities: list[str] | None, focus: str, top_n: int,
                       today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    rooms = await store.all()
    dongs: dict[str, list[Room]] = {}
    for r in rooms:
        dongs.setdefault(r.dong, []).append(r)
    centroids = {d: (sum(x.lat for x in rs) / len(rs), sum(x.lng for x in rs) / len(rs)) for d, rs in dongs.items()}

    pl: Place | None = None
    if place:
        pl = await resolve(place, centroids)
        if pl is None:
            return {"ok": False, "error": "place_not_found",
                    "display_text": (f"'{place}' 위치를 찾지 못했어요. 학교·역·동 이름으로 다시 알려 주세요. "
                                     "예: 연세대, 이대, 서강대, 홍대, 신촌역, 창천동")}

    focus = FOCUS_ALIASES.get(focus, focus)
    w = WEIGHTS.get(focus, WEIGHTS["균형"])
    life_kinds = [k for k in (facilities or []) if k in FACILITY_KINDS] or DEFAULT_FACILITIES
    mi_limit = None
    if move_in_by:
        try:
            mi_limit = date.fromisoformat(move_in_by[:10])
        except ValueError:
            mi_limit = None
    deal = None if deal in (None, "", "상관없음", "무관") else deal
    want_struct = [s for s in (structures or []) if s]

    rejected = {"보증금": 0, "월 고정비": 0, "거래 유형": 0, "구조": 0, "옵션": 0, "거리": 0, "입주일": 0, "반지하·옥탑": 0}
    pool: list[Candidate] = []
    for r in rooms:
        km = haversine_km(pl.lat, pl.lng, r.lat, r.lng) if pl else None
        trip = commute(km) if km is not None else None
        checks = [
            ("보증금", max_deposit is None or r.deposit <= max_deposit),
            ("월 고정비", max_monthly is None or r.monthly_fixed <= max_monthly),
            ("거래 유형", deal is None or r.deal == deal),
            ("구조", not want_struct or any(s.replace(" 원룸", "") in r.structure for s in want_struct)),
            ("옵션", not must_options or all(o in r.options for o in must_options)),
            ("거리", max_trip_min is None or trip is None or trip["minutes"] <= max_trip_min),
            ("입주일", mi_limit is None or r.move_in_date is None or r.move_in_date <= mi_limit),
            ("반지하·옥탑", (include_semi_basement or not r.semi_basement) and (include_rooftop or not r.rooftop)),
        ]
        failed = [k for k, ok in checks if not ok]
        if failed:
            if len(failed) == 1:
                rejected[failed[0]] += 1
            continue
        pool.append(Candidate(r, km, trip, _life_minutes(r, life_kinds), _cond(r)))

    if not pool:
        blocker = max(rejected.items(), key=lambda kv: kv[1])
        hint = ""
        if blocker[1] > 0:
            hint = f" '{blocker[0]}' 조건만 풀면 {blocker[1]}곳이 더 나와요."
            if blocker[0] == "월 고정비" and max_monthly is not None:
                hint += " 월 고정비 상한을 조금 올려 볼까요?"
            elif blocker[0] == "보증금" and max_deposit is not None:
                hint += " 보증금을 부모님과 다시 상의해 볼 수도 있어요."
        return {"ok": True, "count": 0, "items": [], "rejected_single_reason": rejected,
                "display_text": f"조건에 딱 맞는 방이 지금은 없어요.{hint}"}

    def cost_basis(r: Room) -> float:
        return r.monthly_fixed + r.deposit * DEPOSIT_MONTHLY_RATE

    costs = [cost_basis(c.room) for c in pool]
    dists = [c.km for c in pool if c.km is not None]
    lifes = [c.life_min for c in pool]
    conds = [c.cond for c in pool]
    for c in pool:
        parts = {
            "cost": _minmax(costs, cost_basis(c.room), invert=True),
            "dist": _minmax(dists, c.km, invert=True) if c.km is not None and dists else 0.5,
            "life": _minmax(lifes, c.life_min, invert=True),
            "cond": _minmax(conds, c.cond, invert=False),
        }
        c.parts = parts
        c.score = round(100 * sum(w[k] * parts[k] for k in w), 1)
    pool.sort(key=lambda c: (-c.score, c.room.monthly_fixed, c.room.id))
    top: list[Candidate] = []
    for c in pool:  # 같은 방이 두 번 올라온 매물(같은 동·구조·가격·층, 50m 이내)은 하나만 보여 준다
        if any(is_duplicate(c.room, t.room) for t in top):
            continue
        top.append(c)
        if len(top) >= top_n:
            break

    real_trips = False
    if pl is not None and kakao.enabled():  # 추천한 방만 카카오맵으로 실제 경로 시간을 조회(저장하지 않음)
        results = await asyncio.gather(*(kakao.trip((c.room.lat, c.room.lng), (pl.lat, pl.lng)) for c in top),
                                       return_exceptions=True)
        for c, t in zip(top, results):
            if isinstance(t, dict):
                c.trip = t
                real_trips = True

    items, lines = [], []
    head = f"{pl.name} 기준으로 " if pl else ""
    lines.append(f"{head}조건에 맞는 방 {len(pool)}곳 중 {len(top)}곳을 골랐어요." if len(pool) > len(top)
                 else f"{head}조건에 맞는 방 {len(pool)}곳을 찾았어요.")
    for i, c in enumerate(top, 1):
        r = c.room
        why = _reasons(c, pool, pl, life_kinds)
        warn = cautions(r, today)
        if max_trip_min is not None and c.trip and c.trip.get("source") == "kakao" and c.trip["minutes"] > max_trip_min:
            warn.insert(0, f"실제 경로로는 {c.trip['minutes']}분이라 원하신 {max_trip_min}분보다 길어요")
        price = (f"전세 {money(r.deposit)}" if r.deal == "전세" else
                 f"보증금 {r.deposit:,} / 월세 {r.rent:,}") + (f" / 관리비 {r.maint:,}" if r.maint is not None else " / 관리비 미확인")
        lines.append("")
        lines.append(f"{i}) {r.title} · {r.id}")
        lines.append(f"   {price} (만원) → 매달 {money(r.monthly_fixed)}" + ("" if r.maint is not None else " + 관리비"))
        sub = [x for x in [c.trip["text"] + f"({pl.name})" if c.trip and pl else None, r.floor_text,
                           f"{r.pyeong:g}평" if r.pyeong else None, f"입주 {r.move_in_text}" if r.move_in_text else None] if x]
        lines.append("   " + " · ".join(sub))
        if why:
            lines.append("   좋은 점: " + " / ".join(why))
        if warn:
            lines.append("   확인할 점: " + " / ".join(warn[:2]))
        items.append({
            "rank": i, "room_id": r.id, "title": r.title, "deal": r.deal, "deposit_manwon": r.deposit,
            "rent_manwon": r.rent, "maint_manwon": r.maint, "monthly_fixed_manwon": r.monthly_fixed,
            "trip": c.trip, "floor": r.floor_text, "pyeong": r.pyeong, "move_in": r.move_in_text,
            "score": c.score, "score_parts": {k: round(v, 3) for k, v in c.parts.items()},
            "reasons": why, "cautions": warn,
        })
    link = map_link(pl, [c.room.id for c in top], [c.room for c in top])
    lines.append("")
    lines.append(f"지도에서 보기: {link}")
    dd = max((r.data_date for r in rooms if r.data_date), default=None)
    if dd:
        how = "카카오맵 실시간 경로 기준" if real_trips else "직선거리로 추정"
        lines.append(f"(매물 정보 {dd.isoformat()} 기준 · 이동 시간은 {how})")
    return {"ok": True, "count": len(pool), "focus": focus, "place": pl.name if pl else None,
            "trip_source": "kakao" if real_trips else "estimate",
            "items": items, "map_link": link, "display_text": "\n".join(lines)}


async def room_detail(store: RoomStore, room_id: str, place: str | None = None,
                      today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    r = await store.get(room_id)
    if r is None:
        return {"ok": False, "error": "not_found", "display_text": f"{room_id} 매물을 찾지 못했어요. 매물 번호를 다시 확인해 주세요."}
    pl = None
    if place:
        pl = await resolve(place, {})
    trip = commute(haversine_km(pl.lat, pl.lng, r.lat, r.lng)) if pl else None
    if pl and kakao.enabled():
        try:
            real = await kakao.trip((r.lat, r.lng), (pl.lat, pl.lng))
            trip = real or trip
        except Exception:  # noqa: BLE001
            pass
    fac = ", ".join(f"{k} {v}분" for k, v in r.facilities.items())
    lines = [
        f"{r.title} · {r.id}",
        f"가격: {r.price_text}",
        f"매달 나가는 돈: {money(r.monthly_fixed)} (월세+관리비" + (")" if r.maint is not None else ", 관리비 미확인)"),
        f"면적·층: {r.area_text} · {r.floor_text}" + (" (반지하)" if r.semi_basement else ""),
        f"입주: {r.move_in_text}" + (f" ({r.move_in_note})" if r.move_in_note else ""),
        f"관리비 포함: {r.maint_includes or '정보 없음'}" + (f" / 별도: {r.maint_excludes}" if r.maint_excludes else ""),
        f"옵션: {', '.join(r.options) if r.options else '정보 없음'}",
        f"주변(도보): {fac}" if fac else "",
    ]
    if trip and pl:
        lines.append(f"{pl.name}까지: {trip['text']}" + ("" if trip.get("source") == "kakao" else "(직선거리 추정)"))
    if r.stations:
        lines.append(f"가까운 역: {', '.join(r.stations[:3])}")
    warn = cautions(r, today)
    if warn:
        lines.append("확인할 점: " + " / ".join(warn))
    inquiry = (f"안녕하세요, 집핏에서 보고 문의드려요.\n[{r.id}] {r.title} · {r.price_text}\n"
               f"1. 지금도 계약 가능한가요?\n"
               f"2. 관리비에 포함된 항목이 {'“' + r.maint_includes + '”가 맞나요?' if r.maint_includes else '무엇인가요?'}\n"
               f"3. 입주 날짜 조정이 가능한가요?\n4. 이번 주에 방을 볼 수 있을까요?\n"
               f"5. 등기부등본과 건축물대장을 계약 전에 볼 수 있을까요?")
    link = map_link(pl, [r.id], [r], radius=300 if pl is None else None)
    lines += ["", "중개사 문의 메시지(복사해서 보내세요):", inquiry, "", f"지도에서 보기: {link}"]
    return {"ok": True, "room_id": r.id, "title": r.title, "deal": r.deal, "deposit_manwon": r.deposit,
            "rent_manwon": r.rent, "maint_manwon": r.maint, "monthly_fixed_manwon": r.monthly_fixed,
            "dong": r.dong, "floor": r.floor_text, "semi_basement": r.semi_basement, "options": r.options,
            "facilities_walk_min": r.facilities, "trip": trip, "cautions": warn, "inquiry_message": inquiry,
            "map_link": link, "display_text": "\n".join(x for x in lines if x is not None)}

