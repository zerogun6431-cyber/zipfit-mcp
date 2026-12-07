"""문의문·요약 같은 문서 초안.

정해진 틀에 매물·일정·시세 숫자를 채워 카톡에 그대로 붙일 문장을 만든다. 모델이 직접 쓰지 않고 도구가 만들기
때문에 같은 입력이면 항상 같은 문장이 나온다(재실행 일관성). 표·제목·굵게 없이 줄바꿈과 번호 목록만 쓰고,
이름·동호수·계좌 같은 개인 정보는 받지 않고 '(이름)'처럼 빈자리로 남긴다.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable

from . import kakao
from .places import Place, commute, haversine_km
from .rooms import Room
from .schedule import add_months, plan
from .search import HIGH_DEPOSIT, KEY_OPTIONS, cautions, money

KINDS = ["방 비교", "중개사 문의", "가격 조정", "서류 요청", "계약 요약", "수리 요청", "퇴실 통보", "보증금 반환"]
_ALIASES = {
    "비교": "방 비교", "비교 요약": "방 비교", "방 비교 요약": "방 비교",
    "문의": "중개사 문의", "문의문": "중개사 문의", "중개사": "중개사 문의", "문의 문자": "중개사 문의",
    "가격": "가격 조정", "네고": "가격 조정", "협상": "가격 조정", "가격 협상": "가격 조정", "가격 조정 요청": "가격 조정",
    "서류": "서류 요청", "서류 요청 문자": "서류 요청",
    "요약": "계약 요약", "계약서 요약": "계약 요약", "계약 한 장 요약": "계약 요약",
    "수리": "수리 요청", "고장": "수리 요청",
    "퇴실": "퇴실 통보", "갱신 거절": "퇴실 통보", "재계약 안 함": "퇴실 통보", "이사 통보": "퇴실 통보",
    "보증금": "보증금 반환", "반환": "보증금 반환", "보증금 반환 요청": "보증금 반환",
}
TENANT = "안녕하세요, (동·호수)에 사는 세입자 (이름)입니다."


def normalize_kind(kind: str | None) -> str | None:
    k = (kind or "").strip()
    if k in KINDS:
        return k
    flat = k.replace(" ", "")
    for name in list(KINDS) + list(_ALIASES):
        if name.replace(" ", "") == flat:
            return _ALIASES.get(name, name)
    return None


def price_text(r: Room) -> str:
    base = f"전세 {money(r.deposit)}" if r.deal == "전세" else f"보증금 {money(r.deposit)} · 월세 {money(r.rent)}"
    return base + (f" · 관리비 {money(r.maint)}" if r.maint is not None else " · 관리비 미확인")


def _doc(kind: str, head: str, message: list[str] | None, notes: list[str] | None = None,
         body: list[str] | None = None, **extra: Any) -> dict[str, Any]:
    """head 한 줄 + (보낼 문자 또는 요약 본문) + 참고."""
    lines = [head]
    msg = "\n".join(message) if message else None
    if msg:
        lines.append(msg)
    if body:
        lines += body
    if notes:
        lines += ["", "참고"] + [f"- {n}" for n in notes]
    return {"ok": True, "kind": kind, "message": msg, "notes": notes or [], "display_text": "\n".join(lines), **extra}


def error(code: str, text: str) -> dict[str, Any]:
    return {"ok": False, "error": code, "display_text": text}


# ---------- 1단계: 중개사 문의 ----------

def inquiry_questions(r: Room) -> list[str]:
    """그 방의 정보 빈칸·주의할 점에 맞춘 질문."""
    q = ["지금도 계약 가능한가요?"]
    if r.maint is None:
        q.append("관리비는 매달 얼마이고, 무엇이 포함되나요?")
    elif r.maint_includes:
        q.append(f"관리비에 포함된 항목이 “{r.maint_includes}”가 맞나요?")
    else:
        q.append(f"관리비 {money(r.maint)}에 무엇이 포함되나요?")
    q.append("입주 날짜 조정이 가능한가요?")
    if r.semi_basement:
        q.append("습기·곰팡이가 있거나 비 올 때 물이 들어온 적이 있나요?")
    if r.rooftop:
        q.append("여름·겨울 냉난방은 어떻게 하고, 단열 공사가 되어 있나요?")
    if r.deal == "전세" or r.deposit >= HIGH_DEPOSIT:
        q.append("근저당이나 먼저 들어온 세입자 보증금이 있나요? 전세보증보험(HUG·HF 등) 가입이 가능한가요?")
    q.append("등기부등본과 건축물대장을 계약 전에 볼 수 있을까요?")
    q.append("이번 주에 방을 볼 수 있을까요?")
    return q


def inquiry_text(r: Room) -> str:
    return (f"안녕하세요, 집핏에서 보고 문의드려요.\n[{r.id}] {r.title} · {r.price_text}\n"
            + "\n".join(f"{i}. {x}" for i, x in enumerate(inquiry_questions(r), 1)))


def broker_inquiry(r: Room) -> dict[str, Any]:
    return _doc("중개사 문의", "중개사 문의 문자(복사해서 보내세요):", inquiry_text(r).split("\n"),
                ["답을 받으면 그대로 붙여 주세요. 계약 전 점검에 반영해 드릴게요."], room_id=r.id)


# ---------- 1단계: 방 비교 ----------

async def _trip(r: Room, pl: Place | None) -> dict | None:
    if pl is None:
        return None
    if kakao.enabled():   # 실제 경로(저장하지 않음). 막히면 직선거리 추정
        try:
            real = await kakao.trip((r.lat, r.lng), (pl.lat, pl.lng))
            if isinstance(real, dict):
                return real
        except Exception:  # noqa: BLE001
            pass
    return commute(haversine_km(pl.lat, pl.lng, r.lat, r.lng))


def _best(rooms: list[Room], value: Callable[[Room], Any], fmt: Callable[[Any], str], biggest: bool = False) -> str | None:
    vals = [(value(r), r) for r in rooms if value(r) is not None]
    if not vals:
        return None
    target = max(v for v, _ in vals) if biggest else min(v for v, _ in vals)
    ids = [r.id for v, r in vals if v == target]
    return f"{', '.join(ids)}({fmt(target)})"


async def compare_rooms(rooms: list[Room], pl: Place | None, today: date) -> dict[str, Any]:
    trips = [await _trip(r, pl) for r in rooms]
    head = f"방 {len(rooms)}곳 비교 요약" + (f"({pl.name} 기준)" if pl else "") + ". 부모님께 그대로 보내도 돼요."
    body: list[str] = []
    for i, (r, t) in enumerate(zip(rooms, trips), 1):
        sub = [f"{pl.name}까지 {t['text']}" if (pl and t) else None, r.floor_text,
               f"{r.pyeong:g}평" if r.pyeong else None, f"입주 {r.move_in_text}" if r.move_in_text else None]
        opts = [o for o in KEY_OPTIONS if o in r.options]
        body += ["", f"{i}) {r.id} {r.title}",
                 f"   {price_text(r)} → 매달 {money(r.monthly_fixed)}" + ("" if r.maint is not None else " + 관리비"),
                 "   " + " · ".join(x for x in sub if x),
                 "   옵션: " + (", ".join(opts) if opts else "정보 없음")]
        warn = cautions(r, today)
        if warn:
            body.append("   확인할 점: " + " / ".join(warn[:2]))
    minutes = {r.id: t["minutes"] for r, t in zip(rooms, trips) if t}
    summary = [
        ("매달 가장 적게 나가는 방", _best(rooms, lambda r: r.monthly_fixed, money)),
        ("보증금이 가장 적은 방", _best(rooms, lambda r: r.deposit, money)),
        ("가장 가까운 방", _best(rooms, lambda r: minutes.get(r.id), lambda m: f"{pl.name}까지 약 {m}분") if pl else None),
        ("가장 넓은 방", _best(rooms, lambda r: r.pyeong, lambda p: f"{p:g}평", biggest=True)),
    ]
    body += ["", "한눈에 보기"] + [f"- {k}: {v}" for k, v in summary if v]
    body.append("- 1년 동안 매달 내는 돈 합계: " + " · ".join(
        f"{r.id} {money(r.monthly_fixed * 12)}" + ("" if r.maint is not None else "+관리비") for r in rooms))
    real = any(t and t.get("source") == "kakao" for t in trips)
    dd = max((r.data_date for r in rooms if r.data_date), default=None)
    tail = []
    if dd:
        tail.append(f"매물 정보 {dd.isoformat()} 기준")
    if pl:
        tail.append("이동 시간은 " + ("카카오맵 실시간 경로" if real else "직선거리 추정"))
    if tail:
        body += ["", "(" + " · ".join(tail) + ")"]
    return _doc("방 비교", head, None, None, body, room_ids=[r.id for r in rooms])


# ---------- 1·2단계: 가격 조정 ----------

def price_request(r: Room, desired_deposit: int | None, desired_rent: int | None,
                  market: dict[str, Any] | None) -> dict[str, Any]:
    msg = [f"안녕하세요, [{r.id}] {r.title}({price_text(r)}) 보고 연락드려요.",
           "방이 마음에 들어서 계약을 생각하고 있어요."]
    notes: list[str] = []
    evidence = None
    if market and market.get("ok") and market.get("count"):
        verdict = market.get("verdict")
        if verdict == "비싼 편":
            if market.get("deal") == "전세":
                evidence = (f"국토교통부 실거래가를 보니 최근 {market['scope']} 비슷한 크기 방의 전세 거래 중앙값이 "
                            f"{money(market['median_value'])}이었어요.")
            elif market.get("median_rent") is not None:
                evidence = (f"국토교통부 실거래가를 보니 최근 {market['scope']} 비슷한 크기 방의 월세 거래 중앙값이 "
                            f"보증금 {money(market['median_deposit'])} · 월세 {money(market['median_rent'])}이었어요.")
        elif verdict == "싼 편":
            notes.append("실거래 시세와 비교하면 이미 싼 편이에요. 가격보다 도배·청소·수리 같은 조건을 부탁하는 게 나을 수 있어요.")
        elif verdict == "비슷한 편":
            notes.append("실거래 시세와 비슷한 가격이에요. 크게 깎기보다는 관리비나 입주 조건을 맞춰 보는 걸 권해요.")
    elif market is not None:
        notes.append("실거래 시세를 불러오지 못해 시세 근거 없이 만들었어요.")
    if evidence:
        msg.append(evidence)
    if r.deal == "전세":
        desired_rent = None
    if desired_deposit is not None and desired_rent is not None:
        msg.append(f"보증금 {money(desired_deposit)}, 월세 {money(desired_rent)}으로 맞춰 주실 수 있을까요?")
    elif desired_rent is not None:
        msg.append(f"월세를 {money(desired_rent)}으로 맞춰 주실 수 있을까요?")
    elif desired_deposit is not None:
        msg.append(f"{'전세금' if r.deal == '전세' else '보증금'}을 {money(desired_deposit)}으로 맞춰 주실 수 있을까요?")
    else:
        msg.append("가격을 조금 조정해 주실 수 있을지 여쭤봐요. 어렵다면 입주 전 도배나 청소라도 부탁드려요.")
    msg.append("맞춰 주시면 이번 주 안에 계약 날짜를 잡고 싶어요. 감사합니다.")
    if (desired_rent is not None and desired_rent >= r.rent) or (desired_deposit is not None and desired_rent is None
                                                                  and desired_deposit >= r.deposit):
        notes.append("원하신 금액이 지금 가격과 같거나 높아요. 금액을 다시 확인해 주세요.")
    notes.append("가격이 바뀌면 계약서에 바뀐 금액이 적혔는지 꼭 확인하세요.")
    return _doc("가격 조정", "가격 조정 문자(복사해서 보내세요):", msg, notes, room_id=r.id)


# ---------- 2단계: 계약 전 서류 요청 ----------

def document_request(r: Room | None) -> dict[str, Any]:
    msg = [f"안녕하세요, {f'[{r.id}] {r.title} ' if r else ''}계약 전에 아래 서류를 미리 볼 수 있을까요?",
           "1. 등기부등본(최근 발급본. 계약 당일과 잔금 날에도 다시 확인할게요)",
           "2. 건축물대장",
           "3. 집주인 신분증(계약 당일 확인). 대리인이 나오시면 위임장과 인감증명서",
           "4. 국세·지방세 납세증명서(밀린 세금이 없는지)",
           "5. 다가구 주택이라면 먼저 들어온 세입자들의 보증금·확정일자 현황"]
    if r and (r.deal == "전세" or r.deposit >= HIGH_DEPOSIT):
        msg.append("6. 전세보증보험(HUG·HF 등) 가입이 가능한지도 알려 주세요")
    msg.append("감사합니다.")
    notes = ["집주인은 계약할 때 납세증명서와 확정일자 현황을 세입자에게 보여 줘야 해요(주택임대차보호법, 2023년 4월부터).",
             "등기부등본은 인터넷등기소(www.iros.go.kr)에서 직접 열람할 수도 있어요.",
             "받은 서류(PDF·사진)를 올려 주시면 계약 전 점검을 해 드릴게요."]
    return _doc("서류 요청", "서류 요청 문자(복사해서 보내세요):", msg, notes, room_id=r.id if r else None)


# ---------- 2·3단계: 계약 한 장 요약 ----------

def contract_summary(r: Room | None, deposit: int | None, rent: int | None, maint: int | None,
                     move_in: str | None, contract_date: str | None, months: int, agreed: list[str] | None,
                     today: date) -> dict[str, Any]:
    if r is not None:
        deposit = r.deposit if deposit is None else deposit
        rent = r.rent if rent is None else rent
        maint = r.maint if maint is None else maint
    if deposit is None:
        return error("need_input", "매물 번호나 보증금·월세를 알려 주세요.")
    rent = rent or 0
    monthly = rent + (maint or 0)
    money_line = (f"전세 {money(deposit)}" if rent == 0 else f"보증금 {money(deposit)} · 월세 {money(rent)}") + \
        (f" · 관리비 {money(maint)}" if maint is not None else " · 관리비 미확인") + f" → 매달 {money(monthly)}"
    house = f"[{r.id}] {r.title} · {r.floor_text}" + (f" · {r.pyeong:g}평" if r.pyeong else "") if r else "(주소)"
    body = [f"1. 집: {house}", f"2. 돈: {money_line}"]
    if move_in:
        p = plan(move_in_date=move_in, contract_date=contract_date, balance_date=None, months=months, deposit=deposit,
                 monthly_rent=rent, rent_pay_day=None, include_subsidy_check=False, today=today)
        if not p.get("ok"):
            return error("bad_date", p["display_text"])
        body.append(f"3. 기간: {move_in[:10]} 입주 ~ {p['contract_end']} 만료({months}개월)")
        body.append("4. 꼭 지킬 날짜")
        for e in p["events"]:
            title = e["title"]
            if title.startswith("월세 ") and e.get("rrule"):
                title = f"{title}(매달)"
            body.append(f"   - {e['date']} {title}")
        body += [f"   ※ {w}" for w in p["warnings"]]
    else:
        body += ["3. 기간: 입주일을 알려 주시면 만료일과 꼭 지킬 날짜를 채워 드려요"]
    n = len([x for x in body if x[:2] in ("1.", "2.", "3.", "4.")]) + 1
    if agreed:
        body.append(f"{n}. 계약서에 넣은 특약·약속")
        body += [f"   - {a}" for a in agreed]
        n += 1
    body.append(f"{n}. 꼭 보관할 것: 계약서 원본, 등기부등본(계약일·잔금일 발급본), 보증금·월세 이체 내역, 입주 날 방 사진")
    return _doc("계약 요약", "계약 한 장 요약(보관·부모님 공유용)", None, None, body, room_id=r.id if r else None)


# ---------- 4단계: 집주인에게 보낼 문자 ----------

def repair_request(issue: str | None, since: str | None) -> dict[str, Any]:
    if not issue or not issue.strip():
        return error("need_issue", "무엇이 고장 났는지 알려 주세요. 예: 보일러 온수가 안 나와요")
    when = f"{since[:10]}부터" if since else "며칠 전부터"
    msg = [TENANT,
           f"{when} 이런 문제가 있어요: {issue.strip()}",
           "사진(영상)도 함께 보내 드릴게요. 생활에 꼭 필요한 부분이라 수리를 부탁드려요.",
           "방문 가능한 날짜와 시간을 알려 주시면 맞춰 둘게요. 감사합니다."]
    notes = ["집주인은 집을 쓸 수 있는 상태로 유지해 줄 의무가 있어요(민법 제623조). 전구 같은 작은 소모품은 보통 세입자 몫이에요.",
             "보낸 문자와 사진은 지우지 말고 보관하세요. 계약서 특약에 수리 내용이 있으면 함께 보여 주세요."]
    return _doc("수리 요청", "집주인에게 보낼 수리 요청 문자(복사해서 보내세요):", msg, notes)


def contract_end(end_date: str | None, move_in: str | None, months: int) -> date | None:
    try:
        if end_date:
            return date.fromisoformat(end_date[:10])
        if move_in:
            return add_months(date.fromisoformat(move_in[:10]), months) - timedelta(days=1)
    except ValueError:
        return None
    return None


def leave_notice(end: date, deposit: int | None, today: date) -> dict[str, Any]:
    deadline = add_months(end, -2)
    msg = [TENANT,
           f"계약 만료일({end.isoformat()})에 맞춰 이사하려고 해서, 재계약은 하지 않겠다는 말씀을 미리 드려요.",
           f"만료일에 보증금 {money(deposit)}을 돌려받을 수 있도록 준비 부탁드려요." if deposit
           else "만료일에 보증금을 돌려받을 수 있도록 준비 부탁드려요.",
           "방을 보러 오는 분이 있으면 하루 전에 알려 주세요. 감사합니다."]
    if today <= deadline:
        notes = [f"계약 만료 2개월 전({deadline.isoformat()})까지 집주인에게 닿아야 해요. 보낸 문자는 캡처해 두세요."]
    else:
        notes = [f"만료 2개월 전({deadline.isoformat()})이 지났어요. 아무도 알리지 않았다면 같은 조건으로 연장(묵시적 갱신)됐을 수 있어요.",
                 "그 경우에도 세입자는 언제든 해지를 알릴 수 있고, 집주인이 받은 날부터 3개월 뒤에 효력이 생겨요."]
    return _doc("퇴실 통보", "집주인에게 보낼 퇴실 통보 문자(복사해서 보내세요):", msg, notes, contract_end=end.isoformat())


def deposit_return(end: date, deposit: int | None, today: date) -> dict[str, Any]:
    amount = f"보증금 {money(deposit)}" if deposit else "보증금"
    if today <= end:
        msg = [TENANT,
               f"계약이 {end.isoformat()}에 끝나서 그날 이사하면서 {amount}을 돌려받으려고 해요.",
               "관리비·공과금은 이사 날 기준으로 정산해서 알려 드릴게요. 보증금 받을 계좌는 따로 알려 드릴게요.",
               "반환 일정 확인 부탁드려요. 감사합니다."]
        notes = ["보증금을 받기 전에 주소를 옮기면(전출) 우선순위를 잃을 수 있어요. 못 받으면 임차권등기명령이 등기된 걸 확인한 뒤 이사하세요."]
    else:
        msg = [TENANT,
               f"계약이 {end.isoformat()}에 끝났는데 아직 {amount}을 돌려받지 못했어요.",
               "언제 돌려주실 수 있는지 날짜를 알려 주세요. 보증금 받을 계좌는 따로 알려 드릴게요. 감사합니다."]
        notes = ["아직 이사 전이라면 법원에 임차권등기명령부터 신청하세요. 등기되면 이사해도 순위가 유지돼요.",
                 "그다음 내용증명으로 반환을 요청하고, 주택임대차분쟁조정위원회 조정이나 대한법률구조공단(132) 상담을 받아 보세요.",
                 "법률 자문이 아니라 일반 안내예요."]
    return _doc("보증금 반환", "집주인에게 보낼 보증금 반환 요청 문자(복사해서 보내세요):", msg, notes, contract_end=end.isoformat())
