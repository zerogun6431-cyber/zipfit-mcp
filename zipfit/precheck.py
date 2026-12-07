"""2단계 계약 전 점검과 부모님 확인 카드.

등기부등본(갑구·을구)과 건축물대장에서 읽은 사실을 받아 '안전 / 확인 필요 / 위험'으로 판정한다.
판정 규칙은 고정되어 있어 같은 입력이면 같은 결과가 나온다. 법률 자문이 아니라 점검표다.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from .rooms import Room
from .search import money

# 서울 소액임차인 최우선변제 기준: (적용 시작일, 보증금 상한, 최우선변제액) 단위 만원.
# 기준일은 계약일이 아니라 '가장 먼저 설정된 담보물권(근저당 등)의 설정일'이다.
SEOUL_SMALL_TENANT = [
    (date(2010, 7, 26), 7500, 2500),
    (date(2014, 1, 1), 9500, 3200),
    (date(2016, 3, 31), 10000, 3400),
    (date(2018, 9, 18), 11000, 3700),
    (date(2021, 5, 11), 15000, 5000),
    (date(2023, 2, 21), 16500, 5500),
]
# 현행(2023.2.21~) 기준, 서울 외 지역
CURRENT_OTHER = {
    "과밀억제권역": (14500, 4800),
    "광역시": (8500, 2800),
    "그 밖의 지역": (7500, 2500),
}

LEVELS = ["안전", "확인 필요", "위험"]


def small_tenant_rule(region: str, senior_set_date: date | None) -> tuple[int, int, str] | None:
    """(보증금 상한, 최우선변제액, 설명). 기준을 정할 수 없으면 None."""
    if region in ("서울", "서울특별시", "", None):
        if senior_set_date is None:
            lim, amt = SEOUL_SMALL_TENANT[-1][1:]
            return lim, amt, "현행 서울 기준"
        if senior_set_date < SEOUL_SMALL_TENANT[0][0]:
            return None
        rule = [r for r in SEOUL_SMALL_TENANT if r[0] <= senior_set_date][-1]
        return rule[1], rule[2], f"근저당 설정일({senior_set_date.isoformat()}) 당시 서울 기준"
    if region in CURRENT_OTHER and senior_set_date is None:
        lim, amt = CURRENT_OTHER[region]
        return lim, amt, f"현행 {region} 기준"
    return None


def _d(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def precheck(*, room: Room | None, deposit: int | None, monthly_rent: int | None, region: str,
             owner_matches_landlord: bool | None, trust_registered: bool | None, seizure_or_auction: bool | None,
             mortgage_max_claim: int | None, mortgage_set_date: str | None, senior_deposits: int | None,
             estimated_value: int | None, building_use: str | None, illegal_building: bool | None,
             tax_arrears_checked: bool | None, broker_checked: bool | None) -> dict[str, Any]:
    if deposit is None and room is not None:
        deposit = room.deposit
    if monthly_rent is None and room is not None:
        monthly_rent = room.rent
    deposit = deposit or 0
    findings: list[dict[str, str]] = []

    def add(level: str, item: str, text: str) -> None:
        findings.append({"level": level, "item": item, "text": text})

    # 갑구: 소유자·신탁·압류
    if owner_matches_landlord is False:
        add("위험", "소유자", "계약하려는 사람이 등기부상 소유자와 달라요. 대리 계약이면 위임장과 인감증명서를 확인하고, 보증금은 소유자 명의 계좌로만 보내세요.")
    elif owner_matches_landlord is None:
        add("확인 필요", "소유자", "등기부 갑구의 소유자와 계약하는 사람이 같은지 아직 확인하지 않았어요.")
    if trust_registered:
        add("위험", "신탁", "신탁등기가 있어요. 신탁회사(수탁자)의 동의서 없이 계약하면 보증금을 보호받기 어려워요.")
    if seizure_or_auction:
        add("위험", "압류·경매", "압류·가압류·경매개시 기록이 있어요. 계약을 멈추는 게 안전해요.")
    elif seizure_or_auction is None:
        add("확인 필요", "압류·경매", "등기부 갑구에 압류·가압류·경매 기록이 있는지 확인해 주세요.")

    # 을구: 근저당과 보증금 비율
    senior_date = _d(mortgage_set_date)
    rule = small_tenant_rule(region, senior_date if (mortgage_max_claim or 0) > 0 else None)
    if rule and (mortgage_max_claim or 0) > 0 and senior_date is None:
        rule = (rule[0], rule[1], rule[2] + "(근저당 설정일을 알려 주면 그 당시 기준으로 다시 따져요)")
    covered = bool(rule and deposit <= rule[0] and deposit <= rule[1])
    partly = bool(rule and deposit <= rule[0] and deposit > rule[1])
    if rule:
        if covered:
            protect = (f"보증금 {money(deposit)}은 {rule[2]} 최우선변제 범위(보증금 {money(rule[0])} 이하, {money(rule[1])}까지)에 들어가요. "
                       "입주 당일 전입신고를 하고 계속 살아야 보호받아요.")
        elif partly:
            protect = (f"보증금 {money(deposit)} 중 {money(rule[1])}까지만 최우선변제로 먼저 돌려받을 수 있어요({rule[2]}). "
                       "나머지는 확정일자 순위에 따라요.")
        else:
            protect = f"보증금 {money(deposit)}은 소액임차인 기준({rule[2]}, {money(rule[0])} 이하)을 넘어 최우선변제 대상이 아니에요."
    else:
        protect = "근저당 설정일이 오래됐거나 지역 기준을 정할 수 없어 최우선변제 해당 여부는 전문가 확인이 필요해요."

    ratio = None
    debt = (mortgage_max_claim or 0) + (senior_deposits or 0)
    if mortgage_max_claim is None:
        add("확인 필요", "근저당", "등기부 을구의 근저당(채권최고액)을 아직 확인하지 않았어요.")
    elif debt == 0:
        add("안전", "근저당", "근저당과 먼저 들어온 세입자 보증금이 없어요.")
    elif estimated_value:
        ratio = (debt + deposit) / estimated_value
        pct = round(ratio * 100)
        txt = f"근저당·선순위 보증금 {money(debt)} + 내 보증금 {money(deposit)} = 집값 추정 {money(estimated_value)}의 {pct}%"
        if ratio <= 0.6:
            add("안전", "부채 비율", txt + "예요(60% 이하).")
        elif ratio <= 0.8:
            add("확인 필요", "부채 비율", txt + "예요(60~80%). 경매로 넘어가면 일부를 못 받을 수 있어요.")
        elif covered:
            add("확인 필요", "부채 비율", txt + "로 높지만, 보증금이 최우선변제 범위라 전입신고를 지키면 보호받을 가능성이 커요.")
        else:
            add("위험", "부채 비율", txt + "로 너무 높아요(80% 초과). 보증금을 돌려받지 못할 위험이 커요.")
    else:
        add("확인 필요", "부채 비율", f"근저당 등 {money(debt)}이 있어요. 집 시세(또는 공시가격)를 알려 주면 보증금이 안전한지 비율로 계산해 드려요.")

    if building_use and "다가구" in building_use and senior_deposits is None:
        add("확인 필요", "선순위 보증금", "다가구주택은 먼저 들어온 세입자 보증금도 내 보증금보다 앞설 수 있어요. "
            "집주인이나 중개사에게 선순위 임차보증금 합계를 받아(확정일자 부여현황으로 확인) 알려 주세요.")

    # 건축물대장
    if building_use and "근린생활" in building_use:
        add("확인 필요", "건물 용도", "건축물대장 용도가 근린생활시설이에요. 주택으로 불법 개조했을 수 있어 전세대출·보증보험이 안 될 수 있어요.")
    if illegal_building:
        add("확인 필요", "위반건축물", "건축물대장에 위반건축물 표시가 있어요. 대출·보증보험이 제한되고 원상복구 문제가 생길 수 있어요.")
    if building_use is None and illegal_building is None:
        add("확인 필요", "건축물대장", "정부24에서 건축물대장을 떼서 용도(주택인지)와 위반건축물 표시를 확인해 주세요.")
    elif illegal_building is None:
        add("확인 필요", "위반건축물", "정부24 건축물대장 열람 첫 장 위쪽에 '위반건축물' 표시가 있는지 확인해 주세요.")

    if tax_arrears_checked is not True:
        add("확인 필요", "체납 세금", "집주인의 국세·지방세 체납 여부를 확인해 주세요(완납증명서 요청 또는 계약 뒤 입주 전 미납국세 열람).")
    if broker_checked is not True:
        add("확인 필요", "중개사", "중개사무소가 등록된 곳인지 확인해 주세요(국가공간정보포털 부동산중개업 조회).")

    level_idx = max((LEVELS.index(f["level"]) for f in findings), default=0)
    verdict = LEVELS[level_idx]
    reds = [f for f in findings if f["level"] == "위험"]
    yellows = [f for f in findings if f["level"] == "확인 필요"]
    greens = [f for f in findings if f["level"] == "안전"]

    todo_before = [
        "인터넷등기소에서 등기사항전부증명서 열람(700원) — 갑구 소유자·압류, 을구 근저당 확인",
        "정부24에서 건축물대장 열람(무료) — 용도와 위반건축물 표시 확인",
        "집주인 신분증과 등기부 소유자 이름·생년월일 대조",
    ]
    todo_contract_day = [
        "계약금은 등기부상 소유자 명의 계좌로만 송금",
        "중개대상물 확인·설명서를 받고 서명",
        "특약 문구를 계약서에 넣었는지 확인",
    ]
    todo_balance_day = [
        "잔금 당일 아침 등기부를 다시 열람해 새 근저당·압류가 없는지 확인",
        "입주 당일 전입신고 + 확정일자(정부24 온라인 가능)",
    ]

    room_line = None
    # 매물 번호와 함께 다른 금액을 받으면 그 금액으로 계산하므로, 첫 줄도 계산에 쓴 금액으로 보여 준다
    overridden = room is not None and (deposit != room.deposit or (monthly_rent or 0) != room.rent)
    if room is not None and overridden:
        room_line = f"{room.title} ({room.id}) · 보증금 {money(deposit)} / 월세 {money(monthly_rent or 0)}"
    elif room is not None:
        room_line = f"{room.title} ({room.id}) · {room.price_text}"
    elif monthly_rent is not None:
        room_line = f"보증금 {money(deposit)} / 월세 {money(monthly_rent)}"

    lines = [f"계약 전 점검 결과: {verdict}"]
    if room_line:
        lines.append(room_line)
    if overridden:
        lines.append(f"- 매물에 올라온 가격({room.price_text})과 다른, 알려 주신 금액으로 점검했어요.")
    for f in reds + yellows[:4] + greens[:2]:
        lines.append(f"- [{f['level']}] {f['item']}: {f['text']}")
    if len(yellows) > 4:
        lines.append(f"- 그 밖에 확인할 것 {len(yellows) - 4}개는 아래 목록에 있어요.")
    lines.append(f"- 보증금 보호: {protect}")

    parent = [
        "[집핏] 자취방 계약 전 점검 — 부모님 확인용",
    ]
    if room_line:
        parent.append(f"방: {room_line}")
    if room is not None:
        fixed = (monthly_rent or 0) + (room.maint or 0) if overridden else room.monthly_fixed
        parent.append(f"한 달 고정비: {money(fixed)}" + (" (전기·가스 별도)" if room.maint is not None else " + 관리비(미확인)"))
    parent.append(f"보증금: {money(deposit)}")
    parent.append(f"안전 판정: {verdict}")
    for f in (reds + yellows + greens)[:3]:
        parent.append(f"· {f['item']}: {f['text']}")
    parent.append(f"· 보증금 보호: {protect}")
    parent += [
        "송금 전 꼭 확인해 주세요",
        "1. 입금 계좌 예금주가 등기부상 집주인과 같은지",
        "2. 잔금 당일 아침 등기부를 다시 떼서 새 근저당·압류가 없는지",
        "3. 입주 당일 전입신고와 확정일자를 받는지",
        "(집핏 점검표 결과이며 법률 자문이 아니에요)",
    ]
    return {
        "ok": True, "verdict": verdict, "findings": findings, "debt_ratio": None if ratio is None else round(ratio, 3),
        "small_tenant": {"rule": None if rule is None else {"deposit_limit_manwon": rule[0], "priority_amount_manwon": rule[1], "basis": rule[2]},
                         "fully_covered": covered, "partly_covered": partly, "text": protect},
        "todo": {"계약 전": todo_before, "계약 당일": todo_contract_day, "잔금·입주일": todo_balance_day},
        "parent_card": "\n".join(parent),
        "display_text": "\n".join(lines),
    }
