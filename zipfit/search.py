"""1단계 방 찾기: 조건 필터 → 정해진 점수식으로 순위 → 카톡에 바로 보여 줄 문장.

같은 조건이면 항상 같은 결과가 나오도록 무작위 요소 없이 계산하고, 동점이면 월 고정비·매물ID 순으로 정한다.
"""
from __future__ import annotations

import math
import os
import urllib.parse
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncio

from . import kakao, nearby
from .places import Place, commute, haversine_km, resolve, walk_minutes
from .rooms import FACILITY_KINDS, Room, RoomStore

WEB_APP_URL = os.environ.get("ZIPFIT_WEB_URL", "https://zipfit-mcp.vercel.app/app")
KEY_OPTIONS = ["에어컨", "냉장고", "세탁기", "침대", "책상", "옷장", "인덕션", "가스레인지", "전자레인지"]
DEFAULT_FACILITIES = ["편의점", "지하철역", "버스정류장"]
STALE_DAYS = 30
HIGH_DEPOSIT = 5000  # 만원. 보증금 한도를 모를 때 따로 안내하는 기준(전세·반전세)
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
    near_name: str | None = None          # 시설 종류로 찾을 때 가장 가까운 시설
    near_to: tuple[float, float] | None = None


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


def _reasons(c: Candidate, pool: list[Candidate], where: str | None, life_kinds: list[str]) -> list[str]:
    r, out = c.room, []
    costs = sorted(x.room.monthly_fixed for x in pool)
    if r.deal == "전세":
        out.append(f"전세라 매달 내는 돈은 관리비 {money(r.monthly_fixed)}(보증금 {money(r.deposit)})")
    elif r.monthly_fixed <= costs[len(costs) // 3]:
        dep = f"(보증금 {money(r.deposit)})" if r.deposit >= HIGH_DEPOSIT else ""
        out.append(f"월 고정비 {money(r.monthly_fixed)}으로 후보 중 저렴한 편{dep}")
    if c.trip and where and c.parts and c.parts.get("dist", 0) >= 0.7 and c.trip.get("minutes", 99) <= 15:
        out.append(f"후보 중 {where}에 가까운 편")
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


MAX_MISS_REL = 1.0   # '아깝게 빠진 방': 원하신 값보다 최대 2배(보증금 300 → 600, 월 50 → 100, 10분 → 20분)까지만
CONDITION_ORDER = ["보증금", "월 고정비", "거리", "입주일", "구조", "옵션", "반지하·옥탑", "거래 유형"]
NUMERIC_CONDITIONS = ("보증금", "월 고정비", "거리", "입주일")
# 숫자가 아닌 조건을 풀 때 쓰는 말: (다른 조건과 이어질 때, 문장 끝)
OTHER_RELAX = {"구조": ("구조는 따지지 않고", "구조를 따지지 않으면"),
               "옵션": ("옵션 조건은 빼고", "옵션 조건을 빼면"),
               "반지하·옥탑": ("반지하·옥탑도 포함하고", "반지하·옥탑도 괜찮으면"),
               "거래 유형": ("월세·전세 상관없이", "월세·전세 상관없으면")}


def _round_up(v: float, step: int) -> int:
    return int(math.ceil(v / step) * step)


def ieyo(word: str) -> str:
    """'거리예요' / '거래 유형이에요': 마지막 글자 받침에 맞춘 '예요·이에요'."""
    ch = word[-1:] or "가"
    has_final = "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0
    return word + ("이에요" if has_final else "예요")


def _cost_basis(r: Room) -> float:
    """순위용 매달 부담: 월 고정비 + 보증금을 매달 부담으로 바꾼 값."""
    return r.monthly_fixed + r.deposit * DEPOSIT_MONTHLY_RATE


def _price_line(r: Room) -> str:
    price = (f"전세 {money(r.deposit)}" if r.deal == "전세" else
             f"보증금 {r.deposit:,} / 월세 {r.rent:,}") + (f" / 관리비 {r.maint:,}" if r.maint is not None else " / 관리비 미확인")
    return f"   {price} (만원) → 매달 {money(r.monthly_fixed)}" + ("" if r.maint is not None else " + 관리비")


def _move_text(trip: dict | None, where: str | None, facility: str | None = None) -> str | None:
    """'연세대학교까지 도보 4분', '가장 가까운 헬스장 ○○까지 도보 1분', '편의점까지 도보 1분'."""
    if not trip:
        return None
    if facility:
        return f"{facility}까지 {trip['text']}"
    return f"{where}까지 {trip['text']}" if where else trip["text"]


def _sub_line(r: Room, move: str | None) -> str:
    sub = [x for x in [move, r.floor_text,
                       f"{r.pyeong:g}평" if r.pyeong else None, f"입주 {r.move_in_text}" if r.move_in_text else None] if x]
    return "   " + " · ".join(sub)


@dataclass
class Miss:
    """조건 하나만 안 맞는 방: 얼마나 벗어났는지(rel, 작을수록 아깝다)와 설명."""
    cond: str
    room: Room
    move: str | None   # 이동 문구('도보 약 4분(연세대학교)')
    rel: float
    text: str
    need: Any = None   # 이 방이 들어오려면 필요한 값(보증금·월 고정비·분·날짜)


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

    # 장소: 학교·역·동·주소 같은 한 곳(pl) 또는 '헬스장'처럼 시설 종류(cat)
    pl: Place | None = None
    cat = nearby.category_of(place)
    cat_places: list[dict[str, Any]] | None = None
    if place and cat is None:
        pl = await resolve(place, centroids)
        if pl is None:
            return {"ok": False, "error": "place_not_found",
                    "display_text": (f"'{place}' 위치를 찾지 못했어요. 학교·역·동 이름으로 다시 알려 주세요. "
                                     "예: 연세대, 이대, 서강대, 홍대, 신촌역, 창천동")}
    elif cat is not None and cat.facility is None:
        if not kakao.enabled():
            return {"ok": False, "error": "place_not_found",
                    "display_text": f"{cat.name} 위치는 카카오맵 연결이 있어야 찾을 수 있어요. 학교·역·동 이름으로 알려 주세요."}
        try:
            cat_places = await nearby.find_places(cat, rooms)
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "kakao_error",
                    "display_text": f"지금 {cat.name} 위치를 불러오지 못했어요. 잠시 뒤 다시 물어봐 주세요."}
        if not cat_places:
            return {"ok": False, "error": "place_not_found", "display_text": f"신촌·홍대권에서 {cat.name}을(를) 찾지 못했어요."}
    where_label = pl.name if pl else (cat.name if cat else None)   # '○○에 가까운 편', '(○○)'

    focus = FOCUS_ALIASES.get(focus, focus)
    w = WEIGHTS.get(focus, WEIGHTS["균형"])
    life_kinds = [k for k in (facilities or []) if k in FACILITY_KINDS] or list(DEFAULT_FACILITIES)
    if cat and cat.facility and cat.facility not in life_kinds:
        life_kinds.insert(0, cat.facility)
    mi_limit = None
    if move_in_by:
        try:
            mi_limit = date.fromisoformat(move_in_by[:10])
        except ValueError:
            mi_limit = None
    deal = None if deal in (None, "", "상관없음", "무관") else deal
    want_struct = [s for s in (structures or []) if s]
    # 거래 유형도 보증금도 말하지 않았으면 전세·고액 보증금 방은 따로 안내만: 보증금이 크면 매달 내는 돈이 적어
    # '저렴한 방'으로 1위에 오르는데, 보증금 한도를 모르는 채로 추천하면 오해를 산다
    hide_jeonse = deal is None and max_deposit is None

    def locate(r: Room) -> tuple[float | None, dict | None, str | None, tuple[float, float] | None]:
        """(점수용 거리 km, 이동 정보, 가장 가까운 시설 이름, 그 좌표)."""
        if pl is not None:
            km = haversine_km(pl.lat, pl.lng, r.lat, r.lng)
            return km, commute(km), None, None
        if cat is not None and cat.facility:
            m = r.facilities.get(cat.facility)
            if m is None:
                return None, None, None, None
            return m / 12.0, {"mode": "도보", "minutes": m, "text": f"도보 {m}분"}, None, None
        if cat_places:
            got = nearby.nearest(r, cat_places)
            if got:
                km, near = got
                mins = walk_minutes(km)
                return km, {"mode": "도보", "minutes": mins, "text": f"도보 약 {mins}분"}, near["name"], (near["lat"], near["lng"])
        return None, None, None, None

    def gap(k: str, r: Room, trip: dict | None, missing_opts: list[str]) -> tuple[float, str, Any] | None:
        """조건 k에서 얼마나 벗어났는지: (상대 차이, 설명, 이 방이 들어오려면 필요한 값). 잴 수 없으면 None."""
        if k == "보증금":
            g = r.deposit - max_deposit
            return g / max(max_deposit, 100), f"보증금이 원하신 {money(max_deposit)}보다 {money(g)} 많아요", r.deposit
        if k == "월 고정비":
            g = r.monthly_fixed - max_monthly
            return (g / max(max_monthly, 10), f"매달 내는 돈이 원하신 {money(max_monthly)}보다 {money(g)} 많아요",
                    r.monthly_fixed)
        if k == "거리":
            if not trip:
                return None
            g = trip["minutes"] - max_trip_min
            return (g / max(max_trip_min, 5),
                    f"{where_label}까지 {trip['text'].replace(' 약', '')}이라 원하신 {max_trip_min}분보다 {g}분 더 걸려요",
                    trip["minutes"])
        if k == "입주일":
            if not (r.move_in_date and mi_limit):
                return None
            days = (r.move_in_date - mi_limit).days
            return days / 30, f"입주가 {r.move_in_date.isoformat()} 이후라 원하신 날짜보다 {days}일 늦어요", r.move_in_date
        if k == "옵션":
            return 0.5 * len(missing_opts), "없는 옵션: " + ", ".join(missing_opts), None
        if k == "구조":
            return 1.0, f"구조가 {r.structure}이에요", None
        if k == "반지하·옥탑":
            return 1.0, "반지하예요" if r.semi_basement else "옥탑방이에요", None
        return 1.0, f"{r.deal} 매물이에요", None   # 거래 유형

    rejected = {"보증금": 0, "월 고정비": 0, "거래 유형": 0, "구조": 0, "옵션": 0, "거리": 0, "입주일": 0, "반지하·옥탑": 0}
    any_fail = dict.fromkeys(rejected, 0)
    misses: list[Miss] = []          # 조건 하나만 안 맞는 방
    multis: list[list[Miss]] = []    # 조건 둘 이상이 안 맞는 방(조건마다 하나씩)
    considered = 0
    hidden_jeonse = 0
    pool: list[Candidate] = []
    for r in rooms:
        km, trip, near_name, near_to = locate(r)
        missing_opts = [o for o in (must_options or []) if o not in r.options]
        checks = [
            ("보증금", max_deposit is None or r.deposit <= max_deposit),
            ("월 고정비", max_monthly is None or r.monthly_fixed <= max_monthly),
            ("거래 유형", deal is None or r.deal == deal),
            ("구조", not want_struct or any(s.replace(" 원룸", "") in r.structure for s in want_struct)),
            ("옵션", not missing_opts),
            ("거리", max_trip_min is None or (trip["minutes"] <= max_trip_min if trip else pl is None and cat is None)),
            ("입주일", mi_limit is None or r.move_in_date is None or r.move_in_date <= mi_limit),
            ("반지하·옥탑", (include_semi_basement or not r.semi_basement) and (include_rooftop or not r.rooftop)),
        ]
        failed = [k for k, ok in checks if not ok]
        if hide_jeonse and (r.deal == "전세" or r.deposit >= HIGH_DEPOSIT):
            hidden_jeonse += 0 if failed else 1
            continue
        considered += 1
        where = f"가장 가까운 {cat.name} {near_name}" if near_name else where_label
        move = _move_text(trip, where, cat.name if cat and cat.facility else None)
        if failed:
            for k in failed:
                any_fail[k] += 1
            parts: list[Miss] | None = []
            for k in failed:
                g = gap(k, r, trip, missing_opts)
                if g is None:
                    parts = None
                    break
                parts.append(Miss(k, r, move, *g))
            if len(failed) == 1:
                rejected[failed[0]] += 1
                if parts:
                    misses.append(parts[0])
            elif parts:
                multis.append(sorted(parts, key=lambda m: CONDITION_ORDER.index(m.cond)))
            continue
        c = Candidate(r, km, trip, _life_minutes(r, life_kinds), _cond(r))
        c.near_name, c.near_to = near_name, near_to
        pool.append(c)

    jeonse_note = (f"보증금 {money(HIGH_DEPOSIT)} 이상인 방(전세 포함)도 {hidden_jeonse}곳 있어요. 보려면 보증금 한도를 알려 주세요."
                   if hide_jeonse and hidden_jeonse else None)

    if not pool:
        return _no_match(misses, multis, rejected, any_fail, considered, pl, where_label, max_deposit, jeonse_note)

    costs = [_cost_basis(c.room) for c in pool]
    dists = [c.km for c in pool if c.km is not None]
    lifes = [c.life_min for c in pool]
    conds = [c.cond for c in pool]
    for c in pool:
        parts = {
            "cost": _minmax(costs, _cost_basis(c.room), invert=True),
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
    targets = [(pl.lat, pl.lng) if pl else c.near_to for c in top]
    if kakao.enabled() and any(targets):  # 추천한 방만 카카오맵으로 실제 경로 시간을 조회(저장하지 않음)
        results = await asyncio.gather(*(kakao.trip((c.room.lat, c.room.lng), t) if t else _none() for c, t in zip(top, targets)),
                                       return_exceptions=True)
        for c, t in zip(top, results):
            if isinstance(t, dict):
                c.trip = t
                real_trips = True

    items, lines = [], []
    head = f"{pl.name} 기준으로 " if pl else (f"가까운 {cat.name} 기준으로 " if cat else "")
    lines.append(f"{head}조건에 맞는 방 {len(pool)}곳 중 {len(top)}곳을 골랐어요." if len(pool) > len(top)
                 else f"{head}조건에 맞는 방 {len(pool)}곳을 찾았어요.")
    for i, c in enumerate(top, 1):
        r = c.room
        why = _reasons(c, pool, where_label, life_kinds)
        warn = cautions(r, today)
        if max_trip_min is not None and c.trip and c.trip.get("source") == "kakao" and c.trip["minutes"] > max_trip_min:
            warn.insert(0, f"실제 경로로는 {c.trip['minutes']}분이라 원하신 {max_trip_min}분보다 길어요")
        lines.append("")
        lines.append(f"{i}) {r.title} · {r.id}")
        lines.append(_price_line(r))
        where = f"가장 가까운 {cat.name} {c.near_name}" if c.near_name else where_label
        lines.append(_sub_line(r, _move_text(c.trip, where, cat.name if cat and cat.facility else None)))
        if why:
            lines.append("   좋은 점: " + " / ".join(why))
        if warn:
            lines.append("   확인할 점: " + " / ".join(warn[:2]))
        items.append({
            "rank": i, "room_id": r.id, "title": r.title, "deal": r.deal, "deposit_manwon": r.deposit,
            "rent_manwon": r.rent, "maint_manwon": r.maint, "monthly_fixed_manwon": r.monthly_fixed,
            "trip": c.trip, "nearest": c.near_name, "floor": r.floor_text, "pyeong": r.pyeong, "move_in": r.move_in_text,
            "score": c.score, "score_parts": {k: round(v, 3) for k, v in c.parts.items()},
            "reasons": why, "cautions": warn,
        })
    if jeonse_note:
        lines.append("")
        lines.append(jeonse_note)
    link = map_link(pl, [c.room.id for c in top], [c.room for c in top])
    lines.append("")
    lines.append(f"지도에서 보기: {link}")
    dd = max((r.data_date for r in rooms if r.data_date), default=None)
    if dd:
        if cat and cat.facility:
            how = f"{cat.name}까지 시간은 매물 정보 기준"
        else:
            how = "이동 시간은 " + ("카카오맵 실시간 경로 기준" if real_trips else "직선거리로 추정")
        lines.append(f"(매물 정보 {dd.isoformat()} 기준 · {how})")
    return {"ok": True, "count": len(pool), "focus": focus, "place": pl.name if pl else (f"가까운 {cat.name}" if cat else None),
            "nearby": {"category": cat.name, "places_found": len(cat_places or []),
                       "source": "rooms" if cat.facility else "kakao"} if cat else None,
            "trip_source": "kakao" if real_trips else "estimate", "hidden_jeonse": hidden_jeonse if hide_jeonse else 0,
            "items": items, "map_link": link, "display_text": "\n".join(lines)}


async def _none() -> None:
    return None


def _relax_target(k: str, v: Any) -> Any:
    """조건을 풀 값을 보기 좋게 올림: 보증금 100(1억 이상은 1,000)만원, 월 고정비·거리 5 단위."""
    if k == "보증금":
        return _round_up(v, 1000 if v >= 10000 else 100)
    if k in ("월 고정비", "거리"):
        return _round_up(v, 5)
    return v


def _combo_text(targets: dict[str, Any], where_label: str | None) -> str:
    """'구조는 따지지 않고 보증금은 600만원, 거리는 연세대학교까지 10분까지 넓히면' 같은 한 문장."""
    order = {k: i for i, k in enumerate(CONDITION_ORDER)}
    ks = sorted(targets, key=lambda k: order.get(k, 99))
    others = [k for k in ks if k not in NUMERIC_CONDITIONS]
    nums = [k for k in ks if k in NUMERIC_CONDITIONS]
    if not nums:
        return " ".join([OTHER_RELAX[k][0] for k in others[:-1]] + [OTHER_RELAX[others[-1]][1]])
    phrase = {"보증금": lambda v: f"보증금은 {money(v)}", "월 고정비": lambda v: f"매달 내는 돈은 {money(v)}",
              "거리": lambda v: f"거리는 {where_label}까지 {v}분", "입주일": lambda v: f"입주일은 {v.isoformat()}"}
    head = " ".join(OTHER_RELAX[k][0] for k in others)
    return (head + " " + ", ".join(phrase[k](targets[k]) for k in nums) + "까지 넓히면").strip()


def _fits(parts: list[Miss], targets: dict[str, Any]) -> bool:
    """안 맞는 조건이 모두 targets 안에서 풀리는지."""
    for p in parts:
        if p.cond not in targets:
            return False
        t = targets[p.cond]
        if t is not None and (p.need is None or p.need > t):
            return False
    return True


def _no_match(misses: list[Miss], multis: list[list[Miss]], rejected: dict[str, int], any_fail: dict[str, int],
              considered: int, pl: Place | None, where_label: str | None, max_deposit: int | None,
              jeonse_note: str | None) -> dict[str, Any]:
    """조건을 다 만족하는 방이 없을 때.

    1) 조건 하나만 아깝게 벗어난 방과, 조건별로 얼마나 풀면 몇 곳이 나오는지
    2) 그런 방이 없으면 조건 두 가지가 조금씩 벗어난 방과, 두 조건을 함께 얼마나 풀면 되는지
    3) 그것도 없으면 가장 많이 걸리는 조건과, 다른 조건은 그대로 둘 때 이 동네에서 가능한 최소값
    보증금 한도를 말하지 않았으면 보증금 5,000만원 이상 방은 대안에서 뒤로 미룬다(학생에게 현실적인 방 먼저).
    """
    order = {k: i for i, k in enumerate(CONDITION_ORDER)}
    lines = ["조건에 딱 맞는 방은 지금 없어요."]
    all_single = misses

    def ok(m: Miss) -> bool:   # 거래 유형(월세라고 했는데 전세)은 보증금 규모가 달라 대안으로 보지 않는다
        return m.rel <= MAX_MISS_REL and m.cond != "거래 유형"

    def sort_key(rel: float, r: Room) -> tuple:
        high = max_deposit is None and r.deposit >= HIGH_DEPOSIT
        return (high, round(rel, 6), _cost_basis(r), r.id)

    def pick(cands: list[list[Miss]]) -> list[list[Miss]]:
        out: list[list[Miss]] = []
        for parts in sorted(cands, key=lambda ps: (len(ps),) + sort_key(sum(p.rel for p in ps), ps[0].room)):
            if any(is_duplicate(parts[0].room, x[0].room) for x in out):
                continue
            out.append(parts)
            if len(out) >= 3:
                break
        return out

    misses = [m for m in misses if ok(m)]
    near = pick([[m] for m in misses])

    relax: list[dict[str, Any]] = []
    by_cond: dict[str, list[Miss]] = {}
    for m in misses:
        by_cond.setdefault(m.cond, []).append(m)
    for k, ms in by_cond.items():
        if k in NUMERIC_CONDITIONS and all(m.need is not None for m in ms):
            needs = sorted(m.need for m in ms)
            target = _relax_target(k, needs[min(3, len(needs)) - 1])   # 적어도 3곳(없으면 있는 만큼)이 들어오는 값
            label = {"보증금": f"보증금 {money(target)}까지 올리면", "월 고정비": f"매달 {money(target)}까지 올리면",
                     "거리": f"{where_label}까지 {target}분 거리까지 넓히면"}.get(
                k, f"입주일을 {target.isoformat() if isinstance(target, date) else target}까지 늦추면")
            n = sum(1 for m in ms if m.need <= target)
            relax.append({"condition": k, "value": target.isoformat() if isinstance(target, date) else target,
                          "count": n, "text": label})
        else:
            relax.append({"condition": k, "value": None, "count": len(ms), "text": OTHER_RELAX.get(k, ("", f"'{k}' 조건을 빼면"))[1]})
    relax.sort(key=lambda x: (-x["count"], order.get(x["condition"], 99)))
    relax = relax[:4]

    failing = [[m] for m in all_single] + multis

    def combined_relax(chosen: list[list[Miss]]) -> list[dict[str, Any]]:
        """고른 방들이 모두 들어오도록 여러 조건을 함께 푸는 한 줄과, 그렇게 풀면 몇 곳이 되는지."""
        targets: dict[str, Any] = {}
        for ps in chosen:
            for p in ps:
                if p.cond in NUMERIC_CONDITIONS:
                    targets[p.cond] = max(targets.get(p.cond, p.need), p.need)
                else:
                    targets[p.cond] = None
        targets = {k: (_relax_target(k, v) if v is not None else None) for k, v in targets.items()}
        n = sum(1 for ps in failing if _fits(ps, targets))
        return [{"condition": "+".join(sorted(targets, key=lambda k: order.get(k, 99))),
                 "value": {k: (v.isoformat() if isinstance(v, date) else v) for k, v in targets.items()},
                 "count": n, "text": _combo_text(targets, where_label)}]

    near2: list[list[Miss]] = []
    budget: list[list[Miss]] = []
    if not near:
        near2 = pick([ps for ps in multis if len(ps) <= 3 and all(ok(p) for p in ps)])   # 적게 벗어난 방부터
        if near2:
            relax = combined_relax(near2)
        else:
            # 그래도 없으면 돈(보증금·월 고정비·거래 유형)은 지키고, 나머지 조건과 가장 가까운 방
            money_conds = {"보증금", "월 고정비", "거래 유형"}
            if any_fail["보증금"] or any_fail["월 고정비"]:
                budget = pick([ps for ps in failing if not any(p.cond in money_conds for p in ps)])
                if budget:
                    relax = combined_relax(budget)

    shown = near or near2 or budget
    if near:
        lines[0] += " 조건 하나만 조금 다른 방을 골랐어요."
    elif near2:
        lines[0] += (" 조건 두 가지가 조금씩 다른 방을 골랐어요." if all(len(ps) == 2 for ps in near2)
                     else " 조건 몇 가지가 조금씩 다른 방을 골랐어요.")
    elif budget:
        lines[0] += " 보증금·매달 내는 돈은 맞고 다른 조건이 가장 가까운 방을 골랐어요."
    for i, ps in enumerate(shown, 1):
        r = ps[0].room
        lines += ["", f"{i}) {r.title} · {r.id}", _price_line(r), _sub_line(r, ps[0].move),
                  "   다른 점: " + " / ".join(p.text for p in ps)]
    if relax:
        lines += ["", "조건을 이만큼 풀면 볼 수 있어요"]
        lines += [f"- {x['text']} → {x['count']}곳" for x in relax]
    else:
        top2 = sorted(((k, v) for k, v in any_fail.items() if v), key=lambda kv: (-kv[1], order.get(kv[0], 99)))[:2]
        if top2:
            names = ", ".join(k for k, _ in top2)
            lines += ["", f"조건 한두 가지만 조금 바꿔서는 맞는 방이 없어요. 가장 많이 걸리는 조건은 {ieyo(names)}"
                      f"(전체 {considered}곳 중 " + ", ".join(f"{k} {v}곳" for k, v in top2) + "이 안 맞아요)."]
        mins: dict[str, Miss] = {}
        for m in all_single:
            if m.cond in NUMERIC_CONDITIONS and m.need is not None and (m.cond not in mins or
                                                                        (m.need, m.room.id) < (mins[m.cond].need, mins[m.cond].room.id)):
                mins[m.cond] = m
        if mins:
            lines += ["", "다른 조건은 그대로 두면 이만큼부터 있어요"]
            for k in sorted(mins, key=lambda k: order[k]):
                m = mins[k]
                extra = f"(보증금 {money(m.room.deposit)})" if max_deposit is None and m.room.deposit >= HIGH_DEPOSIT else ""
                lines.append({"보증금": f"- 보증금 {money(m.need)}부터",
                              "월 고정비": f"- 매달 {money(m.need)}부터{extra}",
                              "거리": f"- {where_label}까지 {m.need}분부터",
                              "입주일": f"- 입주 {m.need.isoformat() if isinstance(m.need, date) else m.need}부터"}[k])
    if max_deposit is None and any(ps[0].room.deposit >= HIGH_DEPOSIT for ps in shown):
        lines += ["", f"보증금이 {money(HIGH_DEPOSIT)} 넘는 방(반전세)이 섞여 있어요. 보증금은 얼마까지 가능한지 알려 주시면 그 안에서 다시 찾아볼게요."]
    if jeonse_note:
        lines += ["", jeonse_note]
    if shown:
        lines += ["", f"지도에서 보기: {map_link(pl, [ps[0].room.id for ps in shown], [ps[0].room for ps in shown])}"]
    lines += ["", "어떤 조건을 조정해 볼까요?" if shown else "조건을 조금 바꿔서 다시 찾아볼까요?"]
    return {"ok": True, "count": 0, "items": [], "rejected_single_reason": rejected,
            "near_misses": [{"room_id": ps[0].room.id, "title": ps[0].room.title,
                             "condition": "+".join(p.cond for p in ps), "difference": " / ".join(p.text for p in ps),
                             "monthly_fixed_manwon": ps[0].room.monthly_fixed, "deposit_manwon": ps[0].room.deposit}
                            for ps in shown],
            "relax": relax, "display_text": "\n".join(lines)}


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
    from .documents import inquiry_text   # 문서 도구(write_document)의 '중개사 문의'와 같은 문장
    inquiry = inquiry_text(r)
    link = map_link(pl, [r.id], [r], radius=300 if pl is None else None)
    lines += ["", "중개사 문의 메시지(복사해서 보내세요):", inquiry, "", f"지도에서 보기: {link}"]
    return {"ok": True, "room_id": r.id, "title": r.title, "deal": r.deal, "deposit_manwon": r.deposit,
            "rent_manwon": r.rent, "maint_manwon": r.maint, "monthly_fixed_manwon": r.monthly_fixed,
            "dong": r.dong, "floor": r.floor_text, "semi_basement": r.semi_basement, "options": r.options,
            "facilities_walk_min": r.facilities, "trip": trip, "cautions": warn, "inquiry_message": inquiry,
            "map_link": link, "display_text": "\n".join(x for x in lines if x is not None)}

