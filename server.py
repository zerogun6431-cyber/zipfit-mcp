"""집핏 ZipFit MCP 서버 — Be My Agent 빌더 등록용.

대학생·학부모의 자취방 계약 4단계(방 찾기 → 계약 전 점검·부모님 확인 → 계약서 특약 → 계약 후 일정·지원금)를
도구 8개로 제공한다(문의문·요약 같은 문서 초안 포함). 전송 방식은 Streamable HTTP, 경로 /mcp, 컨테이너 포트 8000.

환경 변수(모두 선택)
  ROOMS_API_URL       매물 API (기본: 집핏 웹 데모 /api/rooms)
  ZIPFIT_WEB_URL      지도 링크를 만들 웹 주소 (기본: https://zipfit-mcp.vercel.app/app)
  KAKAO_JS_KEY        /app 지도용 카카오맵 JavaScript 키 (카카오 디벨로퍼스 > 플랫폼 > Web에 도메인 등록 필요)
  KAKAO_REST_API_KEY  카카오맵: 실제 도보·대중교통 시간, 장소·주소 검색 (시크릿)
  DATA_GO_KR_KEY      공공데이터포털 일반 인증키(Decoding): 건축물대장, 전월세 실거래가 (시크릿)
  PUBLIC_BASE_URL     이 서버의 공개 주소. 있으면 일정 .ics 링크를 만든다
  ZIPFIT_SIMPLE_MCP   설정하면(또는 Vercel에서는 자동) SDK 세션 매니저 없이 무상태 JSON 처리기로 /mcp를 연다
  MCP_AUTH_TOKEN      설정하면 Authorization: Bearer <토큰> 이 있어야 호출 가능 (시크릿)
"""
from __future__ import annotations

import hmac
import os
from datetime import date
from typing import Annotated, Any

import uvicorn
from pydantic import Field
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response

from mcp.server.mcpserver import MCPServer

from zipfit import documents
from zipfit import kakao
from zipfit import market as market_mod
from zipfit import precheck as precheck_mod
from zipfit import public_data
from zipfit import schedule as schedule_mod
from zipfit import subsidy as subsidy_mod
from zipfit import terms as terms_mod
from zipfit.places import resolve
from zipfit.rooms import FACILITY_KINDS, RoomStore, RoomsUnavailable
from zipfit.search import room_detail, search_rooms

INSTRUCTIONS = (
    "집핏: 대학생과 학부모의 자취방 계약 도우미 도구. 단계별로 search_rooms(방 찾기) → get_room(상세·중개사 문의) → "
    "precheck_contract(계약 전 점검·부모님 카드) → draft_special_terms(특약) → plan_after_contract(일정) 순서로 쓰고, "
    "check_housing_support(지원금)와 compare_market_price(주변 실거래 시세)는 필요할 때 쓴다. 방 비교 요약·문의문·가격 조정·서류 요청·"
    "계약 요약·집주인 문자(수리 요청·퇴실 통보·보증금 반환)는 write_document로 만든다. 각 결과의 display_text를 그대로 보여 주고 숫자는 바꾸지 않는다."
)

mcp = MCPServer(name="zipfit", title="집핏 자취방 계약 도우미", instructions=INSTRUCTIONS, version="1.2.0")
store = RoomStore()


async def _guard(coro):
    try:
        return await coro
    except RoomsUnavailable as e:
        return {"ok": False, "error": "rooms_unavailable", "display_text": str(e)}


@mcp.tool(name="search_rooms")
async def search_rooms_tool(
    place: Annotated[str | None, Field(description="매일 가는 곳(학교·역·동). 예: '연세대', '이대', '홍대입구역', '창천동'. "
                                                    "'헬스장'·'도서관'·'스터디카페'·'코인세탁방'·'편의점'처럼 시설 종류를 넣으면 "
                                                    "방마다 가장 가까운 그 시설을 기준으로 찾는다. 모르면 비움")] = None,
    max_deposit_manwon: Annotated[int | None, Field(description="보증금 상한(만원). 부모님이 지원 가능한 금액 포함. 예: 1000")] = None,
    max_monthly_manwon: Annotated[int | None, Field(description="매달 낼 수 있는 상한(만원) = 월세+관리비. 예: 70")] = None,
    deal: Annotated[str | None, Field(description="'월세' / '전세' / 비움(상관없음)")] = None,
    structures: Annotated[list[str] | None, Field(description="원하는 구조. '오픈형', '분리형', '복층형' 중에서. 말이 없으면 비움")] = None,
    must_options: Annotated[list[str] | None, Field(description="꼭 있어야 하는 옵션. 예: ['세탁기','침대','책상']")] = None,
    max_trip_min: Annotated[int | None, Field(description="학교·직장까지 최대 소요 시간(분). 예: 15")] = None,
    move_in_by: Annotated[str | None, Field(description="이 날짜까지 입주 가능해야 함(YYYY-MM-DD). 예: 개강 전 '2027-02-25'")] = None,
    include_semi_basement: Annotated[bool, Field(description="반지하도 괜찮으면 true. 기본 false")] = False,
    include_rooftop: Annotated[bool, Field(description="옥탑방도 괜찮으면 true. 기본 true")] = True,
    facilities: Annotated[list[str] | None, Field(description="가까웠으면 하는 시설. 지원: " + ", ".join(FACILITY_KINDS))] = None,
    focus: Annotated[str, Field(description="가장 중요한 것: '균형' / '가격' / '거리' / '생활'")] = "균형",
    top_n: Annotated[int, Field(description="추천 개수(1~5). 기본 3", ge=1, le=5)] = 3,
) -> dict[str, Any]:
    """[1단계 방 찾기] 신촌·홍대권 매물에서 조건에 맞는 방을 골라 정해진 점수식으로 순위를 매긴다.
    같은 조건이면 항상 같은 결과가 나온다. display_text는 카톡에 그대로 보여 줄 문장이고, map_link는 집핏 지도에서
    추천 방을 번호로 보여 주는 링크다. 결과가 0개면 조건 하나만 조금 벗어난 방(near_misses)과 조건별로 얼마나 풀면
    몇 곳이 나오는지(relax)를 알려 준다. 거래 유형·보증금 한도를 둘 다 말하지 않으면 보증금 5,000만원 이상(전세 포함)은 따로 안내만 한다."""
    return await _guard(search_rooms(
        store, place=place, max_deposit=max_deposit_manwon, max_monthly=max_monthly_manwon, deal=deal,
        structures=structures, must_options=must_options, max_trip_min=max_trip_min, move_in_by=move_in_by,
        include_semi_basement=include_semi_basement, include_rooftop=include_rooftop, facilities=facilities,
        focus=focus, top_n=top_n))


@mcp.tool()
async def get_room(
    room_id: Annotated[str, Field(description="매물 번호. 예: 'L001'")],
    place: Annotated[str | None, Field(description="소요 시간을 계산할 학교·역. 예: '연세대'")] = None,
) -> dict[str, Any]:
    """[1단계 방 찾기] 매물 한 곳의 상세 정보(가격, 관리비 포함 항목, 옵션, 주변 시설 도보 시간, 확인할 점)와
    중개사에게 보낼 문의 메시지, 지도 링크를 돌려준다."""
    return await _guard(room_detail(store, room_id, place))


@mcp.tool()
async def precheck_contract(
    room_id: Annotated[str | None, Field(description="점검할 매물 번호. 있으면 가격을 채우고, 매물 위치로 집 주소를 찾아 건축물대장까지 자동 조회")] = None,
    address: Annotated[str | None, Field(description="계약할 집의 지번 또는 도로명 주소. 예: '서울 마포구 노고산동 31-12'. "
                                                      "매물 번호가 있으면 비워도 된다(사용자가 다른 주소를 말했을 때만 넣기). 있으면 건축물대장을 자동 조회")] = None,
    deposit_manwon: Annotated[int | None, Field(description="보증금(만원). room_id가 없으면 필수")] = None,
    monthly_rent_manwon: Annotated[int | None, Field(description="월세(만원)")] = None,
    region: Annotated[str, Field(description="'서울' / '과밀억제권역' / '광역시' / '그 밖의 지역'")] = "서울",
    owner_matches_landlord: Annotated[bool | None, Field(description="등기부 갑구 소유자 = 계약하는 집주인이면 true, 다르면 false, 모르면 비움")] = None,
    trust_registered: Annotated[bool | None, Field(description="갑구에 신탁등기가 있으면 true")] = None,
    seizure_or_auction: Annotated[bool | None, Field(description="갑구에 압류·가압류·경매개시가 있으면 true, 없으면 false")] = None,
    mortgage_max_claim_manwon: Annotated[int | None, Field(description="을구 근저당 채권최고액 합계(만원). 없으면 0, 모르면 비움")] = None,
    mortgage_set_date: Annotated[str | None, Field(description="가장 먼저 설정된 근저당의 접수일(YYYY-MM-DD)")] = None,
    senior_deposits_manwon: Annotated[int | None, Field(description="다가구 주택에서 먼저 들어온 세입자 보증금 합계(만원)")] = None,
    estimated_value_manwon: Annotated[int | None, Field(description="집(건물) 시세나 공시가격 추정(만원)")] = None,
    building_use: Annotated[str | None, Field(description="건축물대장 주용도. 예: '다가구주택', '다세대주택', '제2종근린생활시설'")] = None,
    illegal_building: Annotated[bool | None, Field(description="건축물대장에 위반건축물 표시가 있으면 true")] = None,
    tax_arrears_checked: Annotated[bool | None, Field(description="집주인 세금 체납 여부를 확인했으면 true")] = None,
    broker_checked: Annotated[bool | None, Field(description="중개사무소 등록을 확인했으면 true")] = None,
) -> dict[str, Any]:
    """[2단계 계약 전 점검·부모님 확인] 등기부등본과 건축물대장에서 읽은 내용으로 '안전 / 확인 필요 / 위험'을 판정하고,
    소액임차인 최우선변제 해당 여부, 계약 전·당일·잔금일 할 일, 부모님께 그대로 보낼 수 있는 parent_card를 만든다.
    사용자가 등기부 PDF·사진을 올리면 그 내용을 읽어 인자로 채운다. 법률 자문이 아니라 점검표다."""
    room = None
    if room_id:
        try:
            room = await store.get(room_id)
        except RoomsUnavailable:
            room = None
    if room is None and deposit_manwon is None:
        return {"ok": False, "error": "need_deposit", "display_text": "보증금 금액이나 매물 번호를 알려 주세요."}
    building, building_note = None, None
    found = None   # 매물 위치로 찾은 집 주소
    if not address and room is not None and kakao.enabled():
        try:
            found = await kakao.coord2address(room.lat, room.lng)
        except Exception:  # noqa: BLE001
            found = None
        if found:
            address = found["jibun"]
    if address:
        building, building_note = await _lookup_building(address)
        if building and building_use is None:
            building_use = building.get("main_purpose")
    result = precheck_mod.precheck(
        room=room, deposit=deposit_manwon, monthly_rent=monthly_rent_manwon, region=region,
        owner_matches_landlord=owner_matches_landlord, trust_registered=trust_registered,
        seizure_or_auction=seizure_or_auction, mortgage_max_claim=mortgage_max_claim_manwon,
        mortgage_set_date=mortgage_set_date, senior_deposits=senior_deposits_manwon,
        estimated_value=estimated_value_manwon, building_use=building_use, illegal_building=illegal_building,
        tax_arrears_checked=tax_arrears_checked, broker_checked=broker_checked)
    if found:
        result["address"] = {"jibun": found["jibun"], "road": found["road"], "from": "room_location"}
        result["display_text"] += "\n- 집 주소: " + found["jibun"] + (f"({found['road']})" if found.get("road") else "")
    if building:
        info = (f"건축물대장({building.get('address')}): 주용도 {building.get('main_purpose') or '?'}"
                + (f"({building['etc_purpose']})" if building.get("etc_purpose") else "")
                + (f", 가구 {building['families']}" if building.get("families") else "")
                + (f", 세대 {building['households']}" if building.get("households") else "")
                + (f", 사용승인 {building['use_approval']}" if building.get("use_approval") else "")
                + ". 위반건축물 표시는 정부24 건축물대장 열람에서 확인하세요.")
        result["building"] = building
        result["display_text"] += "\n- " + info
    elif building_note:
        result["display_text"] += "\n- " + building_note
    if found:
        result["display_text"] += "\n- 계약서와 등기부등본에 이 주소가 그대로 적혀 있는지 확인하고 진행하세요."
    # 부모님께 보낼 카드 링크: 같은 점검 값을 주소에 담는다(정확한 주소는 빼고 건축물대장 용도만)
    from zipfit import share
    link = share.card_url({
        "room_id": room.id if room else None, "deposit_manwon": deposit_manwon, "monthly_rent_manwon": monthly_rent_manwon,
        "region": region, "owner_matches_landlord": owner_matches_landlord, "trust_registered": trust_registered,
        "seizure_or_auction": seizure_or_auction, "mortgage_max_claim_manwon": mortgage_max_claim_manwon,
        "mortgage_set_date": mortgage_set_date, "senior_deposits_manwon": senior_deposits_manwon,
        "estimated_value_manwon": estimated_value_manwon, "building_use": building_use, "illegal_building": illegal_building,
        "tax_arrears_checked": tax_arrears_checked, "broker_checked": broker_checked})
    result["parent_link"] = link
    result["parent_share_text"] = share.kakao_summary(result)
    result["parent_card"] += f"\n카드로 보기: {link}"
    return result


async def _lookup_building(address: str) -> tuple[dict | None, str | None]:
    if not (kakao.enabled() and public_data.enabled()):
        return None, "건축물대장 자동 조회는 카카오맵·공공데이터 키를 연결하면 쓸 수 있어요."
    try:
        a = await kakao.address(address)
        if not a:
            return None, f"'{address}' 주소를 찾지 못해 건축물대장을 조회하지 못했어요. 지번 주소로 다시 알려 주세요."
        b = await public_data.building_title(a["b_code"], a["main_no"], a["sub_no"], a["mountain"])
        if not b:
            return None, f"{a['address_name']}의 건축물대장 표제부가 없어요(무허가·미등재 건물인지 확인 필요)."
        return b, None
    except public_data.TransientError:
        return None, "건축물대장 서버(공공데이터포털)가 잠시 응답하지 않아 자동 조회를 못 했어요. 잠시 뒤 다시 점검하거나 정부24에서 직접 열람해 주세요."
    except Exception as e:  # noqa: BLE001
        return None, f"건축물대장 조회 중 오류가 났어요({type(e).__name__}). 정부24에서 직접 열람해 주세요."


@mcp.tool()
async def compare_market_price(
    room_id: Annotated[str | None, Field(description="비교할 매물 번호. 예: 'L021'")] = None,
    dong: Annotated[str | None, Field(description="매물 번호가 없을 때: 법정동 이름. 예: '창천동'")] = None,
    area_m2: Annotated[float | None, Field(description="매물 번호가 없을 때: 전용면적(㎡)")] = None,
    deposit_manwon: Annotated[int | None, Field(description="매물 번호가 없을 때: 보증금(만원)")] = None,
    monthly_rent_manwon: Annotated[int | None, Field(description="매물 번호가 없을 때: 월세(만원). 전세면 0")] = None,
    months: Annotated[int, Field(description="최근 몇 개월 실거래와 비교할지(3~12). 기본 6", ge=3, le=12)] = 6,
) -> dict[str, Any]:
    """[1·2단계 가격 확인] 국토교통부 전월세 실거래가(연립다세대·단독다가구·오피스텔)에서 같은 동·비슷한 면적·같은 거래 유형의
    최근 거래를 모아 중앙값과 비교해 이 방이 싼 편/비슷한 편/비싼 편인지 알려 준다. "이 가격 괜찮아?", 부모님의 가격 확인에 쓴다."""
    room = None
    if room_id:
        try:
            room = await store.get(room_id)
        except RoomsUnavailable:
            room = None
        if room is None:
            return {"ok": False, "error": "not_found", "display_text": f"{room_id} 매물을 찾지 못했어요."}
    return await market_mod.compare(room=room, dong=dong, area=area_m2, deposit=deposit_manwon,
                                    rent=monthly_rent_manwon, deal=None, months=months)


@mcp.tool()
async def draft_special_terms(
    room_id: Annotated[str | None, Field(description="매물 번호(있으면 옵션·관리비를 자동으로 채움)")] = None,
    has_mortgage: Annotated[bool, Field(description="등기부에 근저당이 있으면 true")] = False,
    early_leave_possible: Annotated[bool, Field(description="휴학·교환학생·졸업 등으로 중간에 나갈 수 있으면 true")] = False,
    contract_months: Annotated[int | None, Field(description="계약 기간(개월). 학기 단위면 6 등")] = None,
    move_in_date: Annotated[str | None, Field(description="입주일(YYYY-MM-DD)")] = None,
    repairs: Annotated[list[str] | None, Field(description="입주 전 고쳐 달라고 할 것. 예: ['도배','곰팡이 제거']")] = None,
    parent_pays_deposit: Annotated[bool, Field(description="부모님이 보증금·월세를 대신 보내면 true")] = False,
    loan_planned: Annotated[bool, Field(description="보증금 대출을 받을 계획이면 true")] = False,
    building_issue: Annotated[bool, Field(description="점검에서 위반건축물·근린생활시설 문제가 나왔으면 true")] = False,
    pets: Annotated[bool, Field(description="반려동물이 있으면 true")] = False,
) -> dict[str, Any]:
    """[3단계 계약서] 상황에 맞는 특약 문구(권리 설정 금지, 체납 세금, 보증금 반환, 옵션 수리, 중도 퇴실, 송금 계좌 등)와
    계약서 쓰는 날 확인할 목록을 만든다."""
    room = None
    if room_id:
        try:
            room = await store.get(room_id)
        except RoomsUnavailable:
            room = None
    return terms_mod.special_terms(
        has_mortgage=has_mortgage, early_leave_possible=early_leave_possible, short_term_months=contract_months,
        move_in_date=move_in_date, repairs=repairs, options=room.options if room else None,
        maintenance_items=room.maint_includes if room else None, maintenance_fee=room.maint if room else None,
        parent_pays_deposit=parent_pays_deposit, loan_planned=loan_planned,
        illegal_or_neighborhood_use=building_issue, pets=pets)


@mcp.tool()
async def plan_after_contract(
    move_in_date: Annotated[str, Field(description="입주일(YYYY-MM-DD)")],
    contract_months: Annotated[int, Field(description="계약 기간(개월). 기본 12", ge=1, le=48)] = 12,
    contract_date: Annotated[str | None, Field(description="계약서 쓴 날(YYYY-MM-DD). 전월세 신고 마감 계산에 씀")] = None,
    balance_date: Annotated[str | None, Field(description="잔금 날(YYYY-MM-DD). 모르면 입주일로 봄")] = None,
    deposit_manwon: Annotated[int, Field(description="보증금(만원)")] = 0,
    monthly_rent_manwon: Annotated[int, Field(description="월세(만원)")] = 0,
    rent_pay_day: Annotated[int | None, Field(description="매달 월세 내는 날(1~31)", ge=1, le=31)] = None,
    include_subsidy_check: Annotated[bool, Field(description="지원금 자격 확인 일정을 넣을지")] = True,
) -> dict[str, Any]:
    """[4단계 계약 후 처리] 전월세 신고 마감, 잔금 날, 전입신고·확정일자, 월세 납부일(반복), 재계약·퇴실 통보 시점,
    계약 만료일을 일정으로 만들고 캘린더 링크를 붙인다."""
    return schedule_mod.plan(move_in_date=move_in_date, contract_date=contract_date, balance_date=balance_date,
                             months=contract_months, deposit=deposit_manwon, monthly_rent=monthly_rent_manwon,
                             rent_pay_day=rent_pay_day, include_subsidy_check=include_subsidy_check)


@mcp.tool()
async def check_housing_support(
    age: Annotated[int | None, Field(description="만 나이")] = None,
    lives_apart_from_parents: Annotated[bool | None, Field(description="부모님과 따로 사는지(자취)")] = None,
    owns_home: Annotated[bool | None, Field(description="본인 명의 집이 있는지")] = None,
    parent_income_pct: Annotated[int | None, Field(description="부모님 포함 가구 소득이 기준중위소득의 몇 %인지")] = None,
    aid_bracket: Annotated[int | None, Field(description="학자금 지원구간(1~10). 소득 % 대신 쓸 수 있음", ge=1, le=10)] = None,
    basic_or_near_poor: Annotated[bool | None, Field(description="기초생활수급·차상위 가구인지")] = None,
    own_income_pct: Annotated[int | None, Field(description="본인(청년) 가구 소득이 기준중위소득의 몇 %인지. 소득이 거의 없으면 0")] = None,
    hometown_far: Annotated[bool | None, Field(description="부모님 집이 학교에서 멀어 통학이 어려운지")] = None,
    lives_in_seoul: Annotated[bool | None, Field(description="서울에 전입하는지")] = True,
    deposit_manwon: Annotated[int | None, Field(description="보증금(만원)")] = None,
    monthly_rent_manwon: Annotated[int | None, Field(description="월세(만원)")] = None,
    maint_manwon: Annotated[int | None, Field(description="관리비(만원)")] = None,
) -> dict[str, Any]:
    """[지원금] 청년월세(국토교통부·서울시)와 주거안정장학금 자격을 확인하고, 받으면 매달 실제 부담이 얼마로 줄어드는지 계산한다.
    모르는 항목은 비워 두면 '확인 필요'로 표시하고 무엇을 더 물어야 하는지 missing_info로 알려 준다."""
    return subsidy_mod.check(age=age, lives_apart_from_parents=lives_apart_from_parents, owns_home=owns_home,
                             parent_income_pct=parent_income_pct, aid_bracket=aid_bracket,
                             basic_or_near_poor=basic_or_near_poor, own_income_pct=own_income_pct,
                             hometown_far=hometown_far, lives_in_seoul=lives_in_seoul, deposit=deposit_manwon,
                             monthly_rent=monthly_rent_manwon, maint=maint_manwon)


@mcp.tool()
async def write_document(
    kind: Annotated[str, Field(description="만들 문서. '방 비교'(매물 2~3개 비교 요약, 부모님 공유용) / '중개사 문의'(그 방에 맞춘 문의 문자) / "
                                           "'가격 조정'(실거래 시세를 근거로 한 가격 조정 문자) / '서류 요청'(계약 전 서류 요청 문자) / "
                                           "'계약 요약'(계약 한 장 요약, 보관·부모님 공유용) / '수리 요청' / '퇴실 통보' / '보증금 반환'(집주인에게 보낼 문자)")],
    room_ids: Annotated[list[str] | None, Field(description="매물 번호. '방 비교'는 2~3개, 나머지는 1개. 예: ['L021','L030']")] = None,
    place: Annotated[str | None, Field(description="'방 비교'에서 거리를 잴 곳(학교·역). 예: '연세대'")] = None,
    desired_deposit_manwon: Annotated[int | None, Field(description="'가격 조정': 원하는 보증금(전세면 전세금, 만원)")] = None,
    desired_rent_manwon: Annotated[int | None, Field(description="'가격 조정': 원하는 월세(만원)")] = None,
    deposit_manwon: Annotated[int | None, Field(description="매물 번호가 없을 때 보증금(만원). '퇴실 통보'·'보증금 반환'·'계약 요약'에 씀")] = None,
    monthly_rent_manwon: Annotated[int | None, Field(description="매물 번호가 없을 때 월세(만원)")] = None,
    move_in_date: Annotated[str | None, Field(description="입주일(YYYY-MM-DD). '계약 요약'의 일정, 만료일 계산에 씀")] = None,
    contract_date: Annotated[str | None, Field(description="계약서 쓴 날(YYYY-MM-DD). '계약 요약'의 전월세 신고 마감 계산에 씀")] = None,
    contract_months: Annotated[int, Field(description="계약 기간(개월). 기본 12", ge=1, le=48)] = 12,
    contract_end_date: Annotated[str | None, Field(description="계약 만료일(YYYY-MM-DD). 모르면 입주일+계약 기간으로 계산")] = None,
    issue: Annotated[str | None, Field(description="'수리 요청': 무엇이 고장 났는지. 예: '보일러 온수가 안 나와요'")] = None,
    issue_since: Annotated[str | None, Field(description="'수리 요청': 언제부터(YYYY-MM-DD)")] = None,
    agreed_terms: Annotated[list[str] | None, Field(description="'계약 요약'에 적을 특약·약속. 예: ['입주 전 도배', '중도 퇴실 시 새 세입자 구하면 위약금 없음']")] = None,
) -> dict[str, Any]:
    """[문서] 문의문·요약 초안을 정해진 틀로 만든다(같은 입력이면 같은 문장). 방 비교 요약, 중개사 문의, 가격 조정 요청,
    계약 전 서류 요청, 계약 한 장 요약, 집주인에게 보낼 수리 요청·퇴실 통보·보증금 반환 문자. display_text를 그대로 보여 준다.
    이름·동호수·계좌는 받지 않고 '(이름)'처럼 빈자리로 남긴다. 법률 자문이 아니라 문장 초안이다."""
    k = documents.normalize_kind(kind)
    if k is None:
        return documents.error("unknown_kind", "만들 수 있는 문서: " + ", ".join(documents.KINDS))
    today = date.today()
    rooms = []
    for rid in room_ids or []:
        try:
            room = await store.get(rid)
        except RoomsUnavailable as e:
            return {"ok": False, "error": "rooms_unavailable", "display_text": str(e)}
        if room is None:
            return documents.error("not_found", f"{rid} 매물을 찾지 못했어요. 매물 번호를 다시 확인해 주세요.")
        if room.id not in [r.id for r in rooms]:
            rooms.append(room)
    first = rooms[0] if rooms else None
    deposit = deposit_manwon if deposit_manwon is not None else (first.deposit if first else None)

    if k == "방 비교":
        if len(rooms) < 2:
            return documents.error("need_rooms", "비교할 매물 번호를 2개 이상 알려 주세요. 예: L021, L030")
        pl = await resolve(place, {}) if place else None
        return await documents.compare_rooms(rooms[:3], pl, today)
    if k in ("중개사 문의", "가격 조정") and first is None:
        return documents.error("need_room", "어느 방인지 매물 번호를 알려 주세요. 예: L021")
    if k == "중개사 문의":
        return documents.broker_inquiry(first)
    if k == "가격 조정":
        market = None
        if public_data.enabled():
            try:
                market = await market_mod.compare(room=first, dong=None, area=None, deposit=None, rent=None, deal=None)
            except Exception:  # noqa: BLE001
                market = {"ok": False}
        return documents.price_request(first, desired_deposit_manwon, desired_rent_manwon, market)
    if k == "서류 요청":
        return documents.document_request(first)
    if k == "계약 요약":
        return documents.contract_summary(first, deposit_manwon, monthly_rent_manwon, None, move_in_date, contract_date,
                                          contract_months, agreed_terms, today)
    if k == "수리 요청":
        return documents.repair_request(issue, issue_since)
    end = documents.contract_end(contract_end_date, move_in_date, contract_months)
    if end is None:
        return documents.error("need_end", "계약 만료일(또는 입주일과 계약 기간)을 알려 주세요. 예: 2028-02-19")
    if k == "퇴실 통보":
        return documents.leave_notice(end, deposit, today)
    return documents.deposit_return(end, deposit, today)


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(request: Request) -> JSONResponse:
    n = None
    try:
        n = len(await store.all())
    except RoomsUnavailable:
        pass
    body = {"ok": True, "rooms": n, "source": store.source, "last_error": store.last_error,
            "today": date.today().isoformat(),
            "integrations": {"kakao_map": kakao.enabled(), "data_go_kr": public_data.enabled()}}
    if request.query_params.get("check"):  # ?check=1: 키로 실제 API를 한 번씩 호출해 응답 파싱까지 확인
        from zipfit import diagnose
        status, body["checks"] = await diagnose.run()
        return JSONResponse(body, status_code=status)
    return JSONResponse(body)


@mcp.custom_route("/card", methods=["GET"])
async def parent_card_page(request: Request) -> HTMLResponse:
    """부모님 확인 카드: 링크에 담긴 점검 값으로 다시 계산해서 보여 준다."""
    from zipfit import share
    try:
        a = share.decode_card(request.query_params.get("d", ""))
    except Exception:  # noqa: BLE001
        return HTMLResponse(share.error_html("카드 링크가 올바르지 않아요."), status_code=400)
    room = None
    if a.get("room_id"):
        try:
            room = await store.get(a["room_id"])
        except RoomsUnavailable:
            room = None
    if room is None and a.get("deposit_manwon") is None:
        return HTMLResponse(share.error_html("카드에 담긴 매물을 찾지 못했어요."), status_code=404)
    result = precheck_mod.precheck(
        room=room, deposit=a.get("deposit_manwon"), monthly_rent=a.get("monthly_rent_manwon"), region=a.get("region", "서울"),
        owner_matches_landlord=a.get("owner_matches_landlord"), trust_registered=a.get("trust_registered"),
        seizure_or_auction=a.get("seizure_or_auction"), mortgage_max_claim=a.get("mortgage_max_claim_manwon"),
        mortgage_set_date=a.get("mortgage_set_date"), senior_deposits=a.get("senior_deposits_manwon"),
        estimated_value=a.get("estimated_value_manwon"), building_use=a.get("building_use"),
        illegal_building=a.get("illegal_building"), tax_arrears_checked=a.get("tax_arrears_checked"),
        broker_checked=a.get("broker_checked"))
    return HTMLResponse(share.card_html(result, a))


@mcp.custom_route("/app", methods=["GET"])
async def web_app(request: Request) -> HTMLResponse:
    from zipfit.webapp import app_html
    try:
        dongs = sorted({r.dong for r in await store.all()})
    except RoomsUnavailable:
        dongs = []
    return HTMLResponse(app_html(dongs))


@mcp.custom_route("/chat", methods=["GET"])
async def chat_page(request: Request) -> HTMLResponse:
    """빌더 운영 엔드포인트 시험용 채팅 페이지(채팅만)."""
    from zipfit.chat_page import chat_html
    return HTMLResponse(chat_html())


@mcp.custom_route("/api/chat", methods=["POST"])
async def api_chat(request: Request) -> JSONResponse:
    """/chat 페이지 → 빌더 운영 엔드포인트 중계. API 키는 서버 환경 변수에만 둔다."""
    import asyncio
    from zipfit.chat_page import call_agent
    code = (os.environ.get("CHAT_PASSCODE") or "").strip()
    if code and not hmac.compare_digest(request.headers.get("x-pass", ""), code):
        return JSONResponse({"ok": False, "error": "비밀번호가 필요해요."}, status_code=401)
    try:
        body = await request.json()
        msg = str(body.get("message", "")).strip()[:4000]
        sid = str(body.get("session_id", "")).strip()[:80]
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": "요청을 읽지 못했어요."}, status_code=400)
    if not msg or not sid:
        return JSONResponse({"ok": False, "error": "메시지와 세션이 필요해요."}, status_code=400)
    return JSONResponse(await asyncio.to_thread(call_agent, msg, sid))


@mcp.custom_route("/api/chats", methods=["GET", "POST"])
async def api_chats(request: Request) -> JSONResponse:
    """/chat 팀 공유 기록. GET: 목록(?sid= 이면 한 대화), POST: {conv} 저장 또는 {delete: sid} 삭제."""
    import asyncio
    from zipfit import chat_store
    code = (os.environ.get("CHAT_PASSCODE") or "").strip()
    if code and not hmac.compare_digest(request.headers.get("x-pass", ""), code):
        return JSONResponse({"ok": False, "error": "비밀번호가 필요해요."}, status_code=401)
    if not chat_store.enabled():
        return JSONResponse({"ok": False, "shared": False, "error": "공유 저장소가 연결되지 않았어요."})
    try:
        if request.method == "GET":
            sid = request.query_params.get("sid", "").strip()
            if sid:
                c = await asyncio.to_thread(chat_store.get, sid)
                return JSONResponse({"ok": bool(c), "shared": True, "conv": c})
            return JSONResponse({"ok": True, "shared": True, "items": await asyncio.to_thread(chat_store.summaries)})
        body = await request.json()
        if body.get("delete"):
            await asyncio.to_thread(chat_store.delete, str(body["delete"]))
            return JSONResponse({"ok": True, "shared": True})
        conv = chat_store.clean(body.get("conv") or {})
        if not conv:
            return JSONResponse({"ok": False, "shared": True, "error": "저장할 대화가 없어요."}, status_code=400)
        await asyncio.to_thread(chat_store.save, conv)
        return JSONResponse({"ok": True, "shared": True})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "shared": True, "error": f"공유 저장소 오류 ({type(e).__name__})"})


@mcp.custom_route("/lab", methods=["GET"])
async def lab_page(request: Request) -> HTMLResponse:
    """지시문 시험장: 빌더 '집핏'과 같은 구조(모델 + 지시문 + MCP 도구 + 글만 남는 대화 기록)를 빌더 밖에서 돌린다."""
    from zipfit.lab import lab_html
    return HTMLResponse(lab_html())


@mcp.custom_route("/api/lab/chat", methods=["POST"])
async def api_lab_chat(request: Request) -> JSONResponse:
    """/lab → Anthropic API + MCP 도구 한 턴. 비밀번호(LAB_PASSCODE 또는 CHAT_PASSCODE)가 없으면 열지 않는다."""
    import asyncio
    from zipfit.lab import passcode, run_turn
    code = passcode()
    if not code:
        return JSONResponse({"ok": False, "error": "서버에 LAB_PASSCODE 가 없어서 시험장을 열 수 없어요(API 키 보호)."}, status_code=403)
    if not hmac.compare_digest(request.headers.get("x-pass", ""), code):
        return JSONResponse({"ok": False, "error": "비밀번호가 필요해요."}, status_code=401)
    try:
        body = await request.json()
        msg = str(body.get("message", "")).strip()[:4000]
        system = str(body.get("system", ""))[:40000]
        history = body.get("history") or []
        mcp_name = str(body.get("mcp", "dev"))
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": "요청을 읽지 못했어요."}, status_code=400)
    if not msg or not system.strip() or not isinstance(history, list):
        return JSONResponse({"ok": False, "error": "메시지와 지시문이 필요해요."}, status_code=400)
    return JSONResponse(await asyncio.to_thread(run_turn, system, history, msg, mcp_name))


@mcp.custom_route("/api/lab/tools", methods=["GET"])
async def api_lab_tools(request: Request) -> JSONResponse:
    """시험장이 쓰는 MCP 서버의 도구·인자 이름(읽기 전용). ?mcp=dev|hosted"""
    import asyncio
    from zipfit.lab import tool_summary
    q = request.query_params
    return JSONResponse(await asyncio.to_thread(tool_summary, q.get("mcp", "dev"), q.get("full") == "1"))


@mcp.custom_route("/v2", methods=["GET"])
async def web_app_v2(request: Request) -> HTMLResponse:
    from zipfit.webapp_v2 import v2_html
    try:
        dongs = sorted({r.dong for r in await store.all()})
    except RoomsUnavailable:
        dongs = []
    return HTMLResponse(v2_html(dongs))


def _b(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


def _i(v: Any) -> int | None:
    if isinstance(v, bool) or v in (None, ""):
        return None
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _s(v: Any, n: int = 200) -> str | None:
    return str(v)[:n] if isinstance(v, (str, int)) and str(v).strip() else None


@mcp.custom_route("/api/v2/check", methods=["POST"])
async def api_v2_check(request: Request) -> JSONResponse:
    """웹 /v2 전용 계약 단계 점검(등기부 묶음 판정 · 계약서 대조 · 잔금 날 재점검). MCP 도구는 바꾸지 않는다."""
    from zipfit import contract_flow
    try:
        body = await request.json()
        assert isinstance(body, dict)
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": "bad_json"}, status_code=400)
    kind = body.get("kind")
    if kind == "registry":
        result = await precheck_contract(
            room_id=_s(body.get("room_id"), 10), address=_s(body.get("address")),
            deposit_manwon=_i(body.get("deposit_manwon")), monthly_rent_manwon=_i(body.get("monthly_rent_manwon")),
            owner_matches_landlord=_b(body.get("owner_matches_landlord")), trust_registered=_b(body.get("trust_registered")),
            seizure_or_auction=_b(body.get("seizure_or_auction")), mortgage_max_claim_manwon=_i(body.get("mortgage_max_claim_manwon")),
            mortgage_set_date=_s(body.get("mortgage_set_date"), 10), senior_deposits_manwon=_i(body.get("senior_deposits_manwon")),
            estimated_value_manwon=_i(body.get("estimated_value_manwon")), illegal_building=_b(body.get("illegal_building")),
            tax_arrears_checked=_b(body.get("tax_arrears_checked")), broker_checked=_b(body.get("broker_checked")))
        if not result.get("ok", True) or "findings" not in result:
            return JSONResponse(result)
        return JSONResponse(contract_flow.registry_report(
            result, injunction=body.get("injunction"), provisional=body.get("provisional"),
            lease_registration=body.get("lease_registration"), id_checked=body.get("id_checked"),
            fixed_date_info=body.get("fixed_date_info"), senior_known=_i(body.get("senior_deposits_manwon")) is not None,
            owner_matches=body.get("owner_matches_landlord"), trust=body.get("trust_registered"), seizure=body.get("seizure_or_auction"),
            tax_checked=body.get("tax_arrears_checked"), broker_checked=body.get("broker_checked")))
    if kind == "contract":
        room = None
        if _s(body.get("room_id"), 10):
            try:
                room = await store.get(_s(body.get("room_id"), 10))
            except RoomsUnavailable:
                room = None
        terms = body.get("special_terms")
        terms = [str(t)[:500] for t in terms[:30]] if isinstance(terms, list) else []
        return JSONResponse(contract_flow.contract_check(
            owner_name=_s(body.get("owner_name"), 40), landlord_name=_s(body.get("landlord_name"), 40),
            agent_contract=body.get("agent_contract") is True,
            registry_address=_s(body.get("registry_address")), contract_address=_s(body.get("contract_address")),
            listed_deposit=room.deposit if room else None, listed_rent=room.rent if room else None,
            deposit=_i(body.get("deposit_manwon")), down_payment=_i(body.get("down_payment_manwon")),
            middle_payment=_i(body.get("middle_payment_manwon")), balance=_i(body.get("balance_manwon")),
            rent=_i(body.get("monthly_rent_manwon")), contract_date=_s(body.get("contract_date"), 10),
            balance_date=_s(body.get("balance_date"), 10), move_in_date=_s(body.get("move_in_date"), 10),
            special_terms=terms, account_holder=_s(body.get("account_holder"), 40),
            has_mortgage=body.get("has_mortgage") is True, parent_pays=body.get("parent_pays") is not False))
    if kind == "recheck":
        before, after = body.get("before"), body.get("after")
        if not isinstance(before, dict) or not isinstance(after, dict):
            return JSONResponse({"ok": False, "error": "need_before_after"}, status_code=400)
        clean = lambda d: {k: (_i(v) if k == "mortgage_max_claim_manwon" else _b(v)) for k, v in d.items()  # noqa: E731
                           if k in ("owner_same", "seizure_or_auction", "trust_registered", "injunction", "provisional",
                                    "lease_registration", "mortgage_max_claim_manwon")}
        return JSONResponse(contract_flow.balance_recheck(clean(before), clean(after)))
    return JSONResponse({"ok": False, "error": "unknown_kind"}, status_code=400)


@mcp.custom_route("/api/rooms", methods=["GET"])
async def api_rooms(request: Request) -> JSONResponse:
    from zipfit.webapp import api_rooms as build
    try:
        rooms = await store.all()
    except RoomsUnavailable as e:
        return JSONResponse({"error": str(e)}, status_code=503)
    return JSONResponse(build(rooms, request.query_params.get("ids")),
                        headers={"Cache-Control": "public, max-age=300"})


@mcp.custom_route("/", methods=["GET"])
async def landing(request: Request) -> HTMLResponse:
    from zipfit.landing import LANDING_HTML
    return HTMLResponse(LANDING_HTML)


@mcp.custom_route("/ics", methods=["GET"])
async def ics(request: Request) -> Response:
    try:
        events = schedule_mod.decode_events(request.query_params.get("d", ""))
    except Exception:  # noqa: BLE001
        return Response("bad request", status_code=400)
    return Response(schedule_mod.ics_text(events), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="zipfit.ics"'})


class BearerAuth:
    def __init__(self, app, token: str):
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/mcp"):
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            got = headers.get("authorization", "").removeprefix("Bearer ").strip() or headers.get("x-api-key", "")
            if not hmac.compare_digest(got, self.token):
                return await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
        return await self.app(scope, receive, send)


def build_app():
    if os.environ.get("VERCEL") or os.environ.get("ZIPFIT_SIMPLE_MCP"):
        # 서버리스: 세션 매니저 없이 요청마다 JSON으로 답하는 무상태 처리기
        from starlette.applications import Starlette
        from starlette.routing import Route

        from zipfit.simple_mcp import make_endpoint
        app = Starlette(routes=[
            Route("/mcp", make_endpoint(mcp), methods=["GET", "POST", "DELETE"]),
            Route("/mcp/", make_endpoint(mcp), methods=["GET", "POST", "DELETE"]),
            Route("/healthz", healthz, methods=["GET"]),
            Route("/ics", ics, methods=["GET"]),
            Route("/app", web_app, methods=["GET"]),
            Route("/v2", web_app_v2, methods=["GET"]),
            Route("/chat", chat_page, methods=["GET"]),
            Route("/api/chat", api_chat, methods=["POST"]),
            Route("/api/chats", api_chats, methods=["GET", "POST"]),
            Route("/lab", lab_page, methods=["GET"]),
            Route("/api/lab/chat", api_lab_chat, methods=["POST"]),
            Route("/api/lab/tools", api_lab_tools, methods=["GET"]),
            Route("/api/v2/check", api_v2_check, methods=["POST"]),
            Route("/card", parent_card_page, methods=["GET"]),
            Route("/api/rooms", api_rooms, methods=["GET"]),
            Route("/", landing, methods=["GET"]),
        ])
    else:
        app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True,
                                      host="0.0.0.0")
    token = os.environ.get("MCP_AUTH_TOKEN", "").strip()
    return BearerAuth(app, token) if token else app


app = build_app()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("ZIPFIT_PORT", "8000")), log_level="info")
