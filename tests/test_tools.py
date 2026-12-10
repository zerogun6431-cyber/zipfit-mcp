import asyncio
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from zipfit import precheck, schedule, subsidy, terms  # noqa: E402
from zipfit.rooms import RoomStore, parse_price  # noqa: E402
from zipfit.search import room_detail, search_rooms  # noqa: E402

TODAY = date(2026, 12, 6)
FIX = ROOT / "tests" / "fixture_rooms.json"


def store():
    return RoomStore(api_url="http://invalid.local/api/rooms", snapshot=FIX)


def run(c):
    return asyncio.run(c)


def search(**kw):
    base = dict(place="연세대", max_deposit=None, max_monthly=None, deal=None, structures=None, must_options=None,
                max_trip_min=None, move_in_by=None, include_semi_basement=False, include_rooftop=True,
                facilities=None, focus="균형", top_n=3, today=TODAY)
    base.update(kw)
    return run(search_rooms(store(), **base))


def test_parse_price():
    assert parse_price("보증금 1,000 / 월세 91 / 관리비 9 (만원)") == ("월세", 1000, 91, 9)
    assert parse_price("전세 9,000만 · 관리비 10만") == ("전세", 9000, 0, 10)
    assert parse_price("보증금 500 / 월세 60") == ("월세", 500, 60, None)


def test_search_filters_and_is_deterministic():
    a = search(max_deposit=1000, max_monthly=70, deal="월세")
    b = search(max_deposit=1000, max_monthly=70, deal="월세")
    assert a["ok"] and a["display_text"] == b["display_text"]
    ids = [i["room_id"] for i in a["items"]]
    assert "L004" not in ids          # 반지하 기본 제외
    assert "L002" not in ids          # 월 110만원
    assert "L005" not in ids          # 전세
    assert "map_link" in a and "ids=" in a["map_link"]
    assert all(i["monthly_fixed_manwon"] <= 70 for i in a["items"])


def test_search_zero_result_hint():
    r = search(max_monthly=40, deal="월세")
    assert r["count"] == 0 and "조건" in r["display_text"]


def test_search_unknown_place():
    r = search(place="화성 어딘가")
    assert r["ok"] is False and r["error"] == "place_not_found"


def test_dong_as_place():
    r = search(place="창천동")
    assert r["ok"] and r["place"] == "창천동"


def test_detail_has_inquiry():
    r = run(room_detail(store(), "l003", "이대", today=TODAY))
    assert r["ok"] and "문의" in r["display_text"] and r["trip"]["mode"] == "도보"


def test_precheck_levels():
    rooms = run(store().all())
    l001 = [x for x in rooms if x.id == "L001"][0]
    safe = precheck.precheck(room=l001, deposit=None, monthly_rent=None, region="서울", owner_matches_landlord=True,
                             trust_registered=False, seizure_or_auction=False, mortgage_max_claim=0,
                             mortgage_set_date=None, senior_deposits=0, estimated_value=None, building_use="다가구주택",
                             illegal_building=False, tax_arrears_checked=True, broker_checked=True)
    assert safe["verdict"] == "안전" and safe["small_tenant"]["fully_covered"]
    risky = precheck.precheck(room=None, deposit=9000, monthly_rent=0, region="서울", owner_matches_landlord=True,
                              trust_registered=False, seizure_or_auction=False, mortgage_max_claim=20000,
                              mortgage_set_date="2019-03-02", senior_deposits=0, estimated_value=30000,
                              building_use="다세대주택", illegal_building=False, tax_arrears_checked=True,
                              broker_checked=True)
    assert risky["verdict"] == "위험" and risky["debt_ratio"] > 0.8
    assert risky["small_tenant"]["rule"]["deposit_limit_manwon"] == 11000
    unknown = precheck.precheck(room=l001, deposit=None, monthly_rent=None, region="서울", owner_matches_landlord=None,
                                trust_registered=None, seizure_or_auction=None, mortgage_max_claim=None,
                                mortgage_set_date=None, senior_deposits=None, estimated_value=None, building_use=None,
                                illegal_building=None, tax_arrears_checked=None, broker_checked=None)
    assert unknown["verdict"] == "확인 필요" and "부모님" in unknown["parent_card"]


def test_terms():
    t = terms.special_terms(has_mortgage=True, early_leave_possible=True, short_term_months=6, move_in_date="2027-02-20",
                            repairs=["도배"], options=["에어컨"], maintenance_items="수도", maintenance_fee=7,
                            parent_pays_deposit=True, loan_planned=False, illegal_or_neighborhood_use=False, pets=False)
    tags = [x["tag"] for x in t["terms"]]
    assert "근저당 처리" in tags and "중도 퇴실" in tags and "송금 계좌" in tags


def test_schedule():
    p = schedule.plan(move_in_date="2027-02-20", contract_date="2027-01-10", balance_date=None, months=12,
                      deposit=1000, monthly_rent=55, rent_pay_day=25, include_subsidy_check=True, today=TODAY)
    titles = [e["title"] for e in p["events"]]
    assert p["contract_end"] == "2028-02-19"
    assert "전월세 신고 마감" in titles and any("월세" in t for t in titles)
    assert p["warnings"]  # 입주가 신고 마감(2/9)보다 늦음
    ev = p["events"]
    assert schedule.decode_events(schedule.encode_events(ev))[0]["title"] == ev[0]["title"]
    assert "BEGIN:VCALENDAR" in schedule.ics_text(ev)


def test_subsidy():
    s = subsidy.check(age=21, lives_apart_from_parents=True, owns_home=False, parent_income_pct=None, aid_bracket=4,
                      basic_or_near_poor=False, own_income_pct=10, hometown_far=True, lives_in_seoul=True,
                      deposit=1000, monthly_rent=55, maint=7)
    st = {p["program"]: p["status"] for p in s["programs"]}
    assert st["청년월세(국토교통부)"] == "해당 가능"
    assert st["청년월세(서울시)"] == "해당 안 됨"      # 본인 소득 48% 이하
    assert st["주거안정장학금(한국장학재단)"] == "해당 안 됨"
    assert s["monthly_burden_manwon"] == {"before": 62, "after": 42, "applied": "청년월세(국토교통부)"}


def test_duplicate_listing_shown_once():
    r = search(max_deposit=1000, max_monthly=70, deal="월세", top_n=5)
    ids = [i["room_id"] for i in r["items"]]
    assert not ("L003" in ids and "L007" in ids)


def test_money_format():
    from zipfit.search import money
    assert money(500) == "500만원" and money(12000) == "1억 2,000만원" and money(90000) == "9억원"


def test_object_particle():
    assert terms.eul("수도") == "수도를" and terms.eul("도배") == "도배를"
    assert terms.eul("곰팡이 제거") == "곰팡이 제거를" and terms.eul("인터넷") == "인터넷을"
    assert terms.eul("○○, ○○") == "○○, ○○을(를)"
    t = terms.special_terms(has_mortgage=False, early_leave_possible=False, short_term_months=None, move_in_date=None,
                            repairs=["도배", "곰팡이 제거"], options=None, maintenance_items="일반(공용) 관리비, 수도",
                            maintenance_fee=3, parent_pays_deposit=False, loan_planned=False,
                            illegal_or_neighborhood_use=False, pets=False)
    assert "을(를)" not in t["display_text"]
    assert "수도를 포함한다" in t["display_text"] and "곰팡이 제거를 마친다" in t["display_text"]


def test_precheck_shows_amount_used():
    l001 = [x for x in run(store().all()) if x.id == "L001"][0]   # 보증금 500 / 월세 50 / 관리비 10
    kw = dict(region="서울", owner_matches_landlord=True, trust_registered=False, seizure_or_auction=False,
              mortgage_max_claim=0, mortgage_set_date=None, senior_deposits=0, estimated_value=None,
              building_use=None, illegal_building=None, tax_arrears_checked=None, broker_checked=None)
    r = precheck.precheck(room=l001, deposit=1000, monthly_rent=55, **kw)
    first = r["display_text"].splitlines()[1]
    assert "보증금 1,000만원 / 월세 55만원" in first and "L001" in first
    assert "알려 주신 금액으로 점검" in r["display_text"]
    assert "한 달 고정비: 65만원" in r["parent_card"] and "보증금: 1,000만원" in r["parent_card"]
    same = precheck.precheck(room=l001, deposit=None, monthly_rent=None, **kw)   # 매물 가격 그대로면 예전과 같음
    assert same["display_text"].splitlines()[1] == f"{l001.title} (L001) · {l001.price_text}"
    assert "알려 주신 금액" not in same["display_text"]


def test_web_app_api_and_page(monkeypatch):
    from zipfit import webapp
    rooms = run(store().all())
    pins = webapp.api_rooms(rooms, None)["pins"]
    assert [p["id"] for p in pins] == sorted(r.id for r in rooms)
    assert {"id", "lat", "lng", "deal", "deposit", "rent", "dong", "monthly_fixed"} <= set(pins[0])
    got = webapp.api_rooms(rooms, "l001, NOPE")["rooms"]
    assert got[0]["ok"] and got[0]["매물ID"] == "L001" and got[1] == {"ok": False, "매물ID": "NOPE"}
    monkeypatch.setenv("KAKAO_JS_KEY", 'k"</script>')
    html = webapp.app_html()
    assert "__CONFIG__" not in html and "</script>\"" not in html and '"kakaoKey": "k\\"\\u003c/script>"' in html
    monkeypatch.delenv("KAKAO_JS_KEY")
    assert '"kakaoKey": ""' in webapp.app_html()


def test_web_app_v2_page(monkeypatch):
    from zipfit import webapp_v2
    monkeypatch.setenv("KAKAO_JS_KEY", 'k"</script>')
    html = webapp_v2.v2_html(["창천동"])
    assert "__CONFIG__" not in html and "</script>\"" not in html and '"kakaoKey": "k\\"\\u003c/script>"' in html
    for word in ("부모님 점검사항", "중개사에게 문의", "비교함 담기", "이 방으로 진행", "서류 확인", "잔금·전입신고"):
        assert word in html
    for word in ("퇴실 통보", "수리 요청", "내용증명"):   # 집핏 범위는 계약을 무사히 마치는 것까지
        assert word not in html


def test_convert_db_row_and_snapshot_has_no_private_fields():
    import json as _json
    from tools.convert_db import convert_row
    row = {"매물번호": "123", "직방 링크": "https://example.com/items/123", "중개사무소": "가나공인중개사", "대표번호": "02-000-0000",
           "거래유형": "전세", "보증금(만원)": "10000", "월세(만원)": "0", "관리비(만원)": "8", "월 고정비(만원)": "8",
           "구": "서대문구", "동": "창천동", "구조": "오픈형 원룸", "전용면적(m²)": "20", "평수": "6", "층": "1층", "건물 층수": "5",
           "반지하": "N", "옥탑": "N", "주차": "N", "입주 가능": "즉시", "위도": "37.56", "경도": "126.93",
           "옵션": "에어컨, 냉장고", "인근 전철역": "신촌역(2호선)", "편의점(도보 분)": "2", "신촌역 직선거리(m)": "675",
           "등록일(추정)": "2026-11-30 00:00:00", "collected_date": "2026-12-06", "road_address": "서울 어딘가 1"}
    r = convert_row(152, row)
    assert r["매물ID"] == "L152" and r["가격"] == "전세 10,000 / 관리비 8 (만원)" and r["층"] == "1층/5층"
    assert r["면적"] == "20㎡(6평)" and r["옵션"] == ["에어컨", "냉장고"] and r["등록일"] == "2026-11-30"
    text = _json.dumps(r, ensure_ascii=False)
    assert "example.com" not in text and "가나공인" not in text and "02-000" not in text and "어딘가" not in text
    from zipfit.rooms import parse_price
    assert parse_price(r["가격"]) == ("전세", 10000, 0, 8)
    snap = ROOT / "data" / "rooms.json"
    if snap.exists():
        s = snap.read_text(encoding="utf-8")
        assert "zigbang" not in s and "직방" not in s and "중개사무소" not in s
        ids = [x["매물ID"] for x in _json.loads(s)["rooms"]]
        assert ids == sorted(ids) and len(ids) == len(set(ids))


def test_parent_card_link_roundtrip_and_page(monkeypatch):
    import pytest
    from zipfit import share
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    args = {"room_id": "l001", "owner_matches_landlord": True, "mortgage_max_claim_manwon": 12000,
            "estimated_value_manwon": 60000, "building_use": "다가구주택", "seizure_or_auction": None,
            "address": "서울 어딘가 1-2", "deposit_manwon": "x", "evil": "<script>"}
    tok = share.encode_card(args)
    assert tok == share.encode_card(dict(reversed(list(args.items()))))       # 순서가 달라도 같은 주소
    back = share.decode_card(tok)
    assert back == {"room_id": "L001", "owner_matches_landlord": True, "mortgage_max_claim_manwon": 12000,
                    "estimated_value_manwon": 60000, "building_use": "다가구주택"}   # 주소·잘못된 값·모르는 키는 빠짐
    assert share.card_url(args).startswith("https://zipfit-mcp.vercel.app/card?d=")
    for bad in ["", "!!!", "a" * 2000, share.encode_card({}).replace("e", "")+"$"]:
        with pytest.raises(Exception):
            share.decode_card(bad)
    l001 = [x for x in run(store().all()) if x.id == "L001"][0]
    r = precheck.precheck(room=l001, deposit=None, monthly_rent=None, region="서울", owner_matches_landlord=True,
                          trust_registered=None, seizure_or_auction=None, mortgage_max_claim=12000, mortgage_set_date=None,
                          senior_deposits=None, estimated_value=60000, building_use="<b>다가구</b>", illegal_building=None,
                          tax_arrears_checked=None, broker_checked=None)
    s = share.kakao_summary(r)
    assert len(s) <= 200 and s.startswith("[집핏]") and "안전 판정" in s and "·" not in s.splitlines()[-1][:1]
    page = share.card_html(r, back)
    assert "부모님 확인 카드" in page and r["verdict"] in page and "og:title" in page
    assert "<b>다가구</b>" not in page and "/app?ids=L001" in page
    # 카톡으로 보내기 버튼: 같은 카드 주소·요약을 담고, 설정 JSON 안의 '<'는 이스케이프
    assert 'id="share"' in page and "카톡으로 보내기" in page and share.card_url(back) in page
    monkeypatch.setenv("KAKAO_JS_KEY", "js</script>key")
    page2 = share.card_html(r, back)
    assert "js</script>key" not in page2 and "js\\u003c/script>key" in page2 and "\"sdk\": \"2.8.5\"" in page2 and "kakao_js_sdk/" in page2


def test_category_words_are_not_specific_places():
    from zipfit import nearby
    assert nearby.category_of("헬스장").name == "헬스장"
    assert nearby.category_of("신촌 헬스장 근처").name == "헬스장"
    assert nearby.category_of("가까운 빨래방").name == "코인세탁방"
    assert nearby.category_of("편의점").facility == "편의점"
    for q in ["신촌역", "연세대", "스타벅스 신촌점", "헬스장 스타벅스", "", None]:
        assert nearby.category_of(q) is None


def test_search_near_any_gym_uses_nearest_one(monkeypatch):
    """'헬스장'이면 헬스장 한 곳이 아니라 방마다 가장 가까운 헬스장. 45곳이 넘는 구역은 4등분해서 다시 찾는다."""
    from zipfit import kakao, nearby
    monkeypatch.setenv("KAKAO_REST_API_KEY", "k")
    gyms = [("짐A", 37.5636, 126.9333), ("짐B", 37.5572, 126.9411), ("요가C", 37.5552, 126.9222)]
    gyms += [(f"헬스{i:02d}", 37.30 + (i % 6) * 0.05, 126.60 + (i // 6) * 0.03) for i in range(60)]   # 매물에서 먼 곳(구역을 쪼개게 만든다)
    calls = []

    async def fake_get(path, params):
        assert path == kakao.KEYWORD and params["query"] == "헬스장"
        x1, y1, x2, y2 = map(float, params["rect"].split(","))
        inside = [g for g in gyms if x1 <= g[2] <= x2 and y1 <= g[1] <= y2]
        calls.append(params["rect"])
        page = int(params["page"])
        docs = [{"id": n, "place_name": n, "x": str(lng), "y": str(lat),
                 "category_name": "스포츠,레저 > 스포츠시설 > " + ("요가" if n.startswith("요가") else "헬스클럽")}
                for n, lat, lng in inside[(page - 1) * 15: page * 15]]
        return {"meta": {"total_count": len(inside), "is_end": page * 15 >= len(inside)}, "documents": docs}
    monkeypatch.setattr(kakao, "get", fake_get)
    monkeypatch.setattr(kakao, "trip", lambda a, b: _async_none())
    monkeypatch.setattr(nearby, "MARGIN_DEG", 0.4)    # 먼 곳까지 범위에 넣어 쪼개기를 시험
    a = search(place="헬스장", max_monthly=70, deal="월세")
    b = search(place="헬스장", max_monthly=70, deal="월세")
    assert a["display_text"] == b["display_text"] and a["nearby"]["places_found"] == 62   # 요가원은 업종이 달라 뺌
    assert len(calls) // 2 > 1                                                             # 구역을 나눠 찾음
    assert a["place"] == "가까운 헬스장" and "가장 가까운 헬스장 짐" in a["display_text"]
    assert {i["nearest"] for i in a["items"]} <= {"짐A", "짐B"}
    l001 = [i for i in a["items"] if i["room_id"] == "L001"]
    assert not l001 or l001[0]["nearest"] == "짐A"


async def _async_none():
    return None


def test_search_facility_word_uses_room_data(monkeypatch):
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    r = search(place="편의점", deal="월세")
    assert r["ok"] and r["nearby"]["source"] == "rooms" and "편의점까지 도보" in r["display_text"]


def test_jeonse_hidden_without_deposit_limit():
    r = search()
    assert "L005" not in [i["room_id"] for i in r["items"]] and r["hidden_jeonse"] >= 1
    assert "보증금 5,000만원 이상인 방(전세 포함)도" in r["display_text"]
    r2 = search(max_deposit=10000)
    assert r2["hidden_jeonse"] == 0 and "이상인 방" not in r2["display_text"]


def test_no_match_shows_near_misses_and_how_much_to_relax():
    r = search(max_monthly=40, deal="월세")
    assert r["count"] == 0
    assert [m["room_id"] for m in r["near_misses"]] == ["L001", "L006", "L003"]   # 덜 벗어난 순, 같은 방(L007)은 한 번
    assert r["near_misses"][0]["difference"] == "매달 내는 돈이 원하신 40만원보다 20만원 많아요"
    assert r["relax"][0] == {"condition": "월 고정비", "value": 65, "count": 4, "text": "매달 65만원까지 올리면"}
    t = r["display_text"]
    assert "조건 하나만 조금 다른 방" in t and "- 매달 65만원까지 올리면 → 4곳" in t and t.endswith("어떤 조건을 조정해 볼까요?")
    assert "L002" not in t                                    # 110만원은 원래 조건의 2배가 넘어 '아깝게 빠진 방'이 아님
    assert search(max_monthly=40, deal="월세")["display_text"] == t
    far = search(max_monthly=20, deal="월세")
    assert far["near_misses"] == [] and "가장 많이 걸리는 조건은 월 고정비" in far["display_text"]
    assert "- 매달 60만원부터" in far["display_text"]          # 다른 조건은 그대로 둘 때 이 동네 최소값


def test_no_match_two_conditions_relaxed_together():
    r = search(max_monthly=40, deal="월세", must_options=["인덕션"], structures=["오픈형"])
    assert r["count"] == 0
    assert [(m["room_id"], m["condition"]) for m in r["near_misses"]] == [
        ("L001", "월 고정비+옵션"), ("L006", "월 고정비+구조"), ("L003", "월 고정비+구조")]
    assert r["near_misses"][0]["difference"] == "매달 내는 돈이 원하신 40만원보다 20만원 많아요 / 없는 옵션: 인덕션"
    assert r["relax"] == [{"condition": "월 고정비+구조+옵션", "value": {"월 고정비": 65, "구조": None, "옵션": None},
                           "count": 4, "text": "구조는 따지지 않고 옵션 조건은 빼고 매달 내는 돈은 65만원까지 넓히면"}]
    t = r["display_text"]
    assert "조건 두 가지가 조금씩 다른 방" in t and t.endswith("어떤 조건을 조정해 볼까요?")
    assert search(max_monthly=40, deal="월세", must_options=["인덕션"], structures=["오픈형"])["display_text"] == t


def test_no_match_keeps_budget_first():
    # 거리 1분·복층은 어느 방도 2배 안에 못 들어온다 → 보증금·월 고정비는 맞는 방을 가장 가까운 순으로
    r = search(place="홍대", max_deposit=500, max_monthly=60, deal="월세", structures=["복층형"], max_trip_min=1)
    assert r["count"] == 0 and r["near_misses"]
    assert all(m["deposit_manwon"] <= 500 and m["monthly_fixed_manwon"] <= 60 for m in r["near_misses"])
    assert "보증금·매달 내는 돈은 맞고 다른 조건이 가장 가까운 방" in r["display_text"]
    assert [(m["room_id"], m["condition"]) for m in r["near_misses"]] == [
        ("L001", "거리+구조"), ("L006", "거리+구조"), ("L004", "거리+구조+반지하·옥탑")]   # 덜 벗어난 방부터
    assert r["relax"][0]["condition"] == "거리+구조+반지하·옥탑" and r["relax"][0]["count"] == 3


def test_no_match_high_deposit_note_and_particle():
    r = search(deal="전세", max_trip_min=10)
    assert [m["room_id"] for m in r["near_misses"]] == ["L005"]
    assert "보증금이 5,000만원 넘는 방(반전세)이 섞여 있어요" in r["display_text"]
    far = search(deal="전세", max_trip_min=1)
    assert "가장 많이 걸리는 조건은 거리, 거래 유형이에요" in far["display_text"]
    from zipfit.search import ieyo
    assert [ieyo(w) for w in ("거리", "보증금", "월 고정비", "반지하·옥탑")] == ["거리예요", "보증금이에요", "월 고정비예요", "반지하·옥탑이에요"]


def test_contract_flow_registry_contract_recheck():
    from zipfit import contract_flow as cf
    from zipfit.precheck import precheck as pc
    l001 = run(store().get("L001"))
    base = pc(room=l001, deposit=None, monthly_rent=None, region="서울", owner_matches_landlord=True, trust_registered=False,
              seizure_or_auction=True, mortgage_max_claim=0, mortgage_set_date=None, senior_deposits=None, estimated_value=None,
              building_use=None, illegal_building=None, tax_arrears_checked=None, broker_checked=None)
    r = cf.registry_report(base, injunction=False, provisional=None, lease_registration=False, id_checked=True, fixed_date_info=None)
    assert r["verdict"] == "위험" and [b["name"] for b in r["bundles"]] == ["소유권", "집주인", "담보와 보증금", "건물"]
    assert "보호를 기대하기 어려워요" in r["protect"]           # 압류가 있으면 보호 문구를 바꾼다
    dep = next(b for b in r["bundles"] if b["name"] == "담보와 보증금")
    assert all("세입자 보증금이 없어요" not in x["text"] for x in dep["items"])   # 모르는 값을 '없음'으로 보지 않는다
    assert r == cf.registry_report(base, injunction=False, provisional=None, lease_registration=False, id_checked=True, fixed_date_info=None)

    from zipfit.terms import special_terms
    rec = [t["text"] for t in special_terms(has_mortgage=False, early_leave_possible=True, short_term_months=12, move_in_date=None, repairs=None,
                                            options=["에어컨"], maintenance_items=None, maintenance_fee=None, parent_pays_deposit=True,
                                            loan_planned=False, illegal_or_neighborhood_use=False, pets=False)["terms"]]
    kw = dict(registry_address="서울 마포구 노고산동 31-12 302호", listed_deposit=500, listed_rent=45, deposit=500, middle_payment=None,
              rent=45, contract_date="2027-01-20", move_in_date="2027-02-20")
    ok = cf.contract_check(owner_name="홍길동", landlord_name="홍 길동", contract_address="서울특별시 마포구 노고산동 31-12, 302호",
                           down_payment=50, balance=450, balance_date="2027-02-20", special_terms=rec, account_holder="홍길동", **kw)
    assert ok["verdict"] == "안전" and not ok["fix_message"]      # 추천 특약 문장은 불리한 문구로 잡지 않는다
    bad = cf.contract_check(owner_name="홍길동", landlord_name="김철수", contract_address="노고산동 31-12 303호", down_payment=50, balance=400,
                            balance_date="2027-02-25", special_terms=["보증금은 새 임차인이 들어오면 반환한다.", "임차인은 전입신고를 하지 않는다."],
                            account_holder="김철수", **kw)
    st = {(x["status"], x["item"]) for x in bad["items"]}
    assert bad["verdict"] == "위험" and {("다름", "임대인"), ("다름", "주소"), ("다름", "계약금·잔금"), ("다름", "잔금일"), ("다름", "송금 계좌"),
                                       ("빠짐", "특약: 보증금 반환"), ("위험", "불리한 문구")} <= st
    assert "1. " in bad["fix_message"] and "계좌번호" not in bad["fix_message"]

    same = cf.balance_recheck({"mortgage_max_claim_manwon": 0, "seizure_or_auction": False}, {
        "owner_same": True, "seizure_or_auction": False, "trust_registered": False, "injunction": False, "provisional": False,
        "lease_registration": False, "mortgage_max_claim_manwon": 0})
    assert same["verdict"] == "안전"
    new_debt = cf.balance_recheck({"mortgage_max_claim_manwon": 0}, {"owner_same": True, "mortgage_max_claim_manwon": 12000})
    assert new_debt["verdict"] == "위험" and "1억 2,000만원" in new_debt["display_text"]


def test_api_v2_check_endpoint(monkeypatch):
    monkeypatch.setenv("ZIPFIT_SIMPLE_MCP", "1")
    from starlette.testclient import TestClient
    import importlib, server as srv
    client = TestClient(importlib.reload(srv).build_app())
    r = client.post("/api/v2/check", json={"kind": "registry", "room_id": "L001", "owner_matches_landlord": True,
                                           "seizure_or_auction": False, "mortgage_max_claim_manwon": 0}).json()
    assert r["ok"] and r["verdict"] in ("안전", "확인 필요", "위험") and r["bundles"]
    r = client.post("/api/v2/check", json={"kind": "contract", "room_id": "L001", "owner_name": "a", "landlord_name": "b"}).json()
    assert r["verdict"] == "위험"
    assert client.post("/api/v2/check", json={"kind": "nope"}).status_code == 400
    assert client.post("/api/v2/check", content=b"not json").status_code == 400


def test_chat_page_and_relay(monkeypatch):
    monkeypatch.setenv("ZIPFIT_SIMPLE_MCP", "1")
    monkeypatch.delenv("BMA_API_KEY", raising=False)
    monkeypatch.delenv("BMATEST_API_KEY", raising=False)
    monkeypatch.setenv("CHAT_PASSCODE", "pw")
    from starlette.testclient import TestClient
    import importlib, server as srv
    from zipfit import chat_page
    client = TestClient(importlib.reload(srv).build_app())
    html = client.get("/chat").text
    assert "새 대화" in html and "내려받기" in html and "팀 기록" in html and "zipfit_chat_log_v1" in html and "sierra-a89fa-fe7cd7.agent.be-myagent.ai" in html and "pk_" not in html
    assert "function md(" in html and "/*__MD_JS__*/" not in html and 'target="_blank"' in html   # Playground처럼 굵게·링크로 보여 줌
    assert client.post("/api/chat", json={"message": "hi", "session_id": "s"}).status_code == 401
    r = client.post("/api/chat", json={"message": "hi", "session_id": "s"}, headers={"X-Pass": "pw"}).json()
    assert r["ok"] is False and "BMA_API_KEY" in r["error"]          # 키가 없으면 친절한 안내
    assert chat_page._text({"outputs": [{"outputs": [{"results": {"message": {"text": "답"}}}]}]}) == "답"
    monkeypatch.setenv("BMA_AGENT_URL", "https://x.agent.be-myagent.ai")
    assert chat_page.agent_url() == "https://x.agent.be-myagent.ai/agent/v1/run"


def test_lab_page_and_turn(monkeypatch):
    """/lab: 빌더와 같은 구조(모델 + 지시문 + MCP 도구, 글만 남는 기록)를 가짜 MCP·가짜 Anthropic으로 한 턴 돌려 본다."""
    import io, json as _json, importlib
    from starlette.testclient import TestClient
    import server as srv
    from zipfit import lab

    # 기록: 글만 남기고, 같은 역할은 합치고, assistant로 시작하면 버린다
    msgs = lab.build_messages([{"role": "assistant", "text": "x"}, {"role": "user", "text": "a"},
                               {"role": "user", "text": "b"}, {"role": "assistant", "text": "c"}], "d")
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"] and msgs[0]["content"] == "a\n\nb"
    # SSE 응답에서 id가 맞는 메시지 꺼내기
    sse = 'event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"tools":[]}}\n\n'
    assert lab.parse_rpc(sse, "text/event-stream", 2)["result"] == {"tools": []}
    assert lab.mcp_url("dev") and lab.mcp_url("http://evil") is None          # 정해진 MCP 주소만

    calls = {"anthropic": 0, "tool_args": None, "sent": []}

    class Resp(io.BytesIO):
        def __init__(self, body, ctype="application/json", sid=None):
            super().__init__(body.encode())
            self.headers = {"content-type": ctype, **({"mcp-session-id": sid} if sid else {})}
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None):
        body = _json.loads(req.data.decode())
        if req.full_url.startswith("https://api.anthropic.com"):
            calls["anthropic"] += 1
            calls["sent"].append(body)
            assert req.headers.get("X-api-key") == "sk-test" and body["model"] == "claude-sonnet-5-5"
            if calls["anthropic"] == 1:
                return Resp(_json.dumps({"stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5},
                    "content": [{"type": "tool_use", "id": "t1", "name": "recommend_rooms", "input": {"base_place": "연세대"}}]}))
            return Resp(_json.dumps({"stop_reason": "end_turn", "usage": {"input_tokens": 20, "output_tokens": 7},
                                     "content": [{"type": "text", "text": "1위 창천동 원룸 (매물 L039)"}]}))
        m = body.get("method")
        if m == "initialize":
            return Resp(_json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {}}), sid="S1")
        if m == "notifications/initialized":
            return Resp("")
        assert req.headers.get("Mcp-session-id") == "S1"
        if m == "tools/list":
            data = {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                {"name": "recommend_rooms", "description": "방 추천", "inputSchema": {"type": "object", "properties": {"base_place": {"type": "string"}}}}]}}
            return Resp("event: message\ndata: " + _json.dumps(data) + "\n\n", ctype="text/event-stream")
        if m == "tools/call":
            calls["tool_args"] = body["params"]
            return Resp(_json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"content": [{"type": "text", "text": "L039 창천동"}]}}))
        raise AssertionError(m)

    monkeypatch.setattr(lab.urllib.request, "urlopen", fake_urlopen)
    lab._tools_cache.clear()
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert "ANTHROPIC_API_KEY" in lab.run_turn("지시문", [], "hi", "dev")["error"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    r = lab.run_turn("지시문", [{"role": "user", "text": "전"}, {"role": "assistant", "text": "답"}], "연세대 방", "dev")
    assert r["ok"] and r["text"].startswith("1위") and calls["tool_args"] == {"name": "recommend_rooms", "arguments": {"base_place": "연세대"}}
    assert r["trace"][0]["tool"] == "recommend_rooms" and r["usage"] == {"input": 30, "output": 12}
    summ = lab.tool_summary("dev")
    assert summ["ok"] and summ["tools"][0] == {"name": "recommend_rooms", "params": ["base_place"], "required": []}
    first = calls["sent"][0]
    assert first["system"] == "지시문" and first["tools"][0]["input_schema"]["properties"]
    assert [m["role"] for m in first["messages"]] == ["user", "assistant", "user"]   # 이전 턴은 글만
    assert calls["sent"][1]["messages"][-1]["content"][0]["type"] == "tool_result"

    # 라우트: 비밀번호가 없으면 닫혀 있고, 틀리면 401, 페이지에 키가 없다
    monkeypatch.setenv("ZIPFIT_SIMPLE_MCP", "1")
    monkeypatch.delenv("LAB_PASSCODE", raising=False)
    monkeypatch.delenv("CHAT_PASSCODE", raising=False)
    client = TestClient(importlib.reload(srv).build_app())
    html = client.get("/lab").text
    assert "function md(" in html and "sk-test" not in html and "zipfit-dev" in html
    payload = {"message": "hi", "system": "s", "history": [], "mcp": "dev"}
    assert client.post("/api/lab/chat", json=payload).status_code == 403
    monkeypatch.setenv("LAB_PASSCODE", "pw")
    assert client.post("/api/lab/chat", json=payload, headers={"X-Pass": "no"}).status_code == 401
    assert client.post("/api/lab/chat", json={**payload, "system": " "}, headers={"X-Pass": "pw"}).status_code == 400


def _bma_response():
    """2026-12-10 직접 호출에서 확인한 운영 엔드포인트 응답 모양."""
    contents = [
        {"type": "text", "text": "신촌역에서 500m 이내"},
        {"type": "tool_use", "name": "recommend_rooms",
         "tool_input": {"base_place": "신촌역", "radius_m": 500, "max_rent": 60},
         "output": {"content": [{"type": "text", "text": '{"ok": false, "안내": "어느 쪽 기준으로 찾을지 물어보세요"}'}]},
         "error": None},
        {"type": "text", "text": "신촌역이 두 곳이에요."},
    ]
    message = {"text": "신촌역이 두 곳이에요.", "data": {"content_blocks": [{"contents": contents}]}}
    return {"outputs": [{"outputs": [{"results": {"message": message}}]}]}


def test_tool_calls_extracted():
    from zipfit import chat_page
    tools = chat_page._tool_calls(_bma_response())
    assert len(tools) == 1 and tools[0]["name"] == "recommend_rooms"
    assert '"base_place": "신촌역"' in tools[0]["input"] and '"radius_m": 500' in tools[0]["input"]
    assert "어느 쪽 기준으로 찾을지 물어보세요" in tools[0]["output"] and tools[0]["error"] is None
    assert chat_page._tool_calls({"outputs": [{"outputs": [{"results": {"message": {"text": "답"}}}] }]}) == []
    assert chat_page._tool_calls({}) == [] and chat_page._tool_calls(None) == []


def test_call_agent_returns_tools(monkeypatch):
    import io, json as _json
    from zipfit import chat_page
    monkeypatch.setenv("BMA_API_KEY", "k-test")
    monkeypatch.setenv("BMA_AGENT_URL", "https://x.agent.be-myagent.ai")

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fake_urlopen(req, timeout=None):
        assert req.headers.get("X-api-key") == "k-test"
        assert _json.loads(req.data.decode())["session_id"] == "s1"
        return Resp(_json.dumps(_bma_response()).encode())

    monkeypatch.setattr(chat_page.urllib.request, "urlopen", fake_urlopen)
    r = chat_page.call_agent("신촌역", "s1")
    assert r["ok"] is True and r["text"] == "신촌역이 두 곳이에요." and len(r["tools"]) == 1
    assert r["tools"][0]["name"] == "recommend_rooms" and r["seconds"] >= 0


def test_chat_store_clean():
    from zipfit import chat_store
    c = chat_store.clean({"sid": "web-1", "author": "건", "name": "신촌 방 찾기", "started": "2026-12-10T05:00:00Z",
                          "turns": [{"role": "user", "text": "연세대", "at": "x"}, {"role": "ai", "text": "답", "seconds": "1.23", "at": "y"},
                                    {"role": "hack", "text": "x"}]})
    assert c["author"] == "건" and c["name"] == "신촌 방 찾기" and [t["role"] for t in c["turns"]] == ["user", "ai"] and c["turns"][1]["seconds"] == 1.2
    assert chat_store.clean({"sid": "", "turns": []}) is None


def test_chat_store_clean_keeps_tool_calls():
    from zipfit import chat_store
    long_out = "x" * 5000
    c = chat_store.clean({"sid": "web-2", "author": "건", "started": "2026-12-10T05:00:00Z",
                          "turns": [{"role": "ai", "text": "답", "seconds": 2, "at": "y",
                                     "tools": [{"name": "recommend_rooms", "input": {"base_place": "신촌역"}, "output": long_out, "error": None},
                                               {"name": "", "input": {}, "output": "x"},
                                               {"name": "find_place", "input": "not-a-dict", "output": "ok"}]}]})
    tools = c["turns"][0]["tools"]
    assert [t["name"] for t in tools] == ["recommend_rooms", "find_place"]
    assert len(tools[0]["output"]) == 2000 and '"base_place": "신촌역"' in tools[0]["input"]
    assert tools[1]["input"] == "not-a-dict"
    c2 = chat_store.clean({"sid": "web-3", "started": "2026-12-10T05:00:00Z",
                           "turns": [{"role": "ai", "text": "답", "seconds": 1, "at": "y", "tools": []}]})
    assert "tools" not in c2["turns"][0]


def test_api_chats_disabled(monkeypatch):
    monkeypatch.delenv("KV_REST_API_URL", raising=False)
    monkeypatch.delenv("KV_REST_API_TOKEN", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_TOKEN", raising=False)
    monkeypatch.delenv("CHAT_PASSCODE", raising=False)
    from starlette.testclient import TestClient
    import importlib, server as srv
    client = TestClient(importlib.reload(srv).build_app())
    r = client.get("/api/chats").json()
    assert r["ok"] is False and r["shared"] is False
