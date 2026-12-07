import asyncio
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from zipfit import kakao, market, public_data  # noqa: E402
from zipfit.rooms import RoomStore  # noqa: E402
from zipfit.search import search_rooms  # noqa: E402

FIX = ROOT / "tests" / "fixture_rooms.json"


def run(c):
    return asyncio.run(c)


def fake_kakao(path, params):
    if path == "/v2/routing/walk":
        dist = abs(float(params["start_y"]) - float(params["end_y"])) * 111000
        return {"status": "OK", "route": {"properties": {"totalTime": int(dist / 1.2), "totalDistance": int(dist)}}}
    if path == "/v2/routing/publictraffic":
        return {"status": "OK", "routes": [
            {"properties": {"totalTime": 1500, "transfers": 1, "fare": {"value": 1550}, "totalDistance": 5000},
             "steps": [{"properties": {"type": "WALKING", "time": 300}}]},
            {"properties": {"totalTime": 1800, "transfers": 0, "fare": {"value": 1550}}, "steps": []}]}
    if path == "/v2/local/search/address.json":
        return {"documents": [{"address_name": "서울 마포구 노고산동 31-12", "x": "126.935", "y": "37.555",
                               "address": {"address_name": "서울 마포구 노고산동 31-12", "b_code": "1144010700",
                                           "main_address_no": "31", "sub_address_no": "12", "mountain_yn": "N"}}]}
    if path == "/v2/local/search/keyword.json":
        return {"documents": [{"place_name": "테스트 학원", "x": "126.94", "y": "37.556", "address_name": "x"}]}
    raise AssertionError(path)


def test_kakao_trip_and_search(monkeypatch):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "test")
    monkeypatch.setattr(kakao, "_get", fake_kakao)
    t = run(kakao.trip((37.555, 126.93), (37.556, 126.93)))
    assert t["mode"] == "도보" and t["source"] == "kakao"
    t2 = run(kakao.trip((37.50, 126.93), (37.60, 126.93)))
    assert t2["mode"] == "대중교통" and t2["minutes"] == 25 and "환승 1회" in t2["text"]
    store = RoomStore(api_url="x", snapshot=FIX)
    r = run(search_rooms(store, place="테스트 학원", max_deposit=1000, max_monthly=70, deal="월세", structures=None,
                         must_options=None, max_trip_min=None, move_in_by=None, include_semi_basement=False,
                         include_rooftop=True, facilities=None, focus="균형", top_n=2, today=date(2026, 12, 6)))
    assert r["trip_source"] == "kakao" and "카카오맵 실시간" in r["display_text"]


def test_building_title(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    body = {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": [
        {"platPlc": "서울특별시 마포구 노고산동 31-12", "mainPurpsCdNm": "단독주택", "etcPurps": "다가구주택",
         "fmlyCnt": "12", "hhldCnt": "0", "useAprDay": "20150301", "totArea": "400", "mainAtchGbCdNm": "주건축물"}]}}}}
    monkeypatch.setattr(public_data, "_fetch", lambda url: json.dumps(body))
    b = run(public_data.building_title("1144010700", "31", "12", False))
    assert b["main_purpose"] == "단독주택" and b["families"] == 12 and b["use_approval"] == "2015-03-01"


RENT_XML = """<?xml version="1.0" encoding="UTF-8"?><response><header><resultCode>000</resultCode><resultMsg>OK</resultMsg></header>
<body><items>{items}</items></body></response>"""
ITEM = "<item><umdNm>{dong}</umdNm><deposit>{dep}</deposit><monthlyRent>{rent}</monthlyRent><excluUseAr>{area}</excluUseAr><dealYear>2026</dealYear><dealMonth>10</dealMonth><dealDay>5</dealDay><floor>3</floor></item>"


def test_market_compare(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    items = "".join(ITEM.format(dong="노고산동", dep=f"{d:,}", rent=r, area=a) for d, r, a in
                    [(500, 50, 20), (1000, 45, 22), (500, 55, 19), (300, 60, 21), (1000, 50, 23), (2000, 40, 20)])
    monkeypatch.setattr(public_data, "_fetch", lambda url: RENT_XML.format(items=items))
    public_data._rent_cache.clear()
    r = run(market.compare(room=None, dong="노고산동", area=20, deposit=500, rent=45, deal=None, months=3,
                           today=date(2026, 12, 6)))
    assert r["ok"] and r["count"] >= 6 and r["verdict"] in ("싼 편", "비슷한 편", "비싼 편")
    assert "노고산동" in r["display_text"]


def test_market_without_key(monkeypatch):
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    r = run(market.compare(room=None, dong="노고산동", area=20, deposit=500, rent=45, deal=None))
    assert r["ok"] is False and r["error"] == "no_key"


# ---- 공식 문서 예시 응답 / 실제 오류 응답으로 파싱 확인 ----

# developers.kakao.com/docs/ko/kakaomap/rest-api 예제 응답(경로 단계 생략)
KAKAO_DOC_WALK = {"route": {"properties": {"totalDistance": 4025, "totalTime": 3914, "landingUrl": "https://map.kakao.com/link/by/walk/x"},
                            "legs": [{"properties": {"distance": 4025, "time": 3914}, "steps": []}]}, "status": "OK"}
KAKAO_DOC_TRANSIT = {"status": "OK", "properties": {"total": 15, "bus": 9, "subway": 1, "busAndSubway": 5},
                     "routes": [{"properties": {"type": "BUS", "totalDistance": 5013, "totalTime": 2115, "transfers": 0,
                                                "fare": {"value": 1350}},
                                 "steps": [{"properties": {"guidance": "마을 76", "type": "BUS", "distance": 4127, "time": 1158}},
                                           {"properties": {"guidance": "도보", "type": "WALKING", "distance": 300, "time": 240}}]}]}
KAKAO_DOC_ADDRESS = {"meta": {"total_count": 4}, "documents": [{
    "address_name": "전북 익산시 부송동 100", "y": "35.97664845766847", "x": "126.99597295767953", "address_type": "REGION_ADDR",
    "address": {"address_name": "전북 익산시 부송동 100", "h_code": "4514069000", "b_code": "4514013400", "mountain_yn": "N",
                "main_address_no": "100", "sub_address_no": "", "x": "126.99597295767953", "y": "35.97664845766847"}}]}
# apis.data.go.kr 에 등록되지 않은 키로 호출했을 때 실제로 받은 응답
DATA_GO_KR_BAD_KEY = """<?xml version="1.0" encoding="UTF-8"?>
<OpenAPI_ServiceResponse>
<cmmMsgHeader>
  <errMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</errMsg>
  <returnAuthMsg>등록되지 않은 서비스키</returnAuthMsg>
  <returnReasonCode>30</returnReasonCode>
</cmmMsgHeader>
</OpenAPI_ServiceResponse>"""


def test_kakao_parsers_match_doc_samples():
    assert kakao.parse_walk(KAKAO_DOC_WALK) == {"minutes": 65, "meters": 4025}
    t = kakao.parse_transit(KAKAO_DOC_TRANSIT)
    assert t["minutes"] == 35 and t["transfers"] == 0 and t["fare_won"] == 1350 and t["walk_minutes"] == 4
    a = kakao.parse_address(KAKAO_DOC_ADDRESS)
    assert a["b_code"] == "4514013400" and a["main_no"] == "100" and a["sub_no"] == "0" and not a["mountain"]
    assert kakao.parse_walk({"status": "TOO_FAR_AWAY"}) is None
    assert kakao.parse_transit({"status": "EQUAL_POINTS"}) is None


def test_data_go_kr_bad_key_message():
    import pytest
    with pytest.raises(RuntimeError, match="등록되지 않은 서비스키"):
        public_data._parse_rent_xml(DATA_GO_KR_BAD_KEY)


def test_encoding_key_is_decoded_once(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "abc%2Bdef%2Fg%3D%3D")   # Encoding 키를 잘못 넣은 경우
    assert public_data.key() == "abc+def/g=="
    assert "serviceKey=abc%2Bdef%2Fg%3D%3D&" in public_data._url("X/Y", {"a": 1})
    monkeypatch.setenv("DATA_GO_KR_KEY", "abc+def/g==")           # Decoding 키
    assert "serviceKey=abc%2Bdef%2Fg%3D%3D&" in public_data._url("X/Y", {"a": 1})


def test_rent_pages_until_total(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    page_xml = ("<response><header><resultCode>000</resultCode></header><body><items>{items}</items>"
                "<numOfRows>2</numOfRows><pageNo>{p}</pageNo><totalCount>3</totalCount></body></response>")
    pages = {1: ITEM.format(dong="창천동", dep="500", rent=50, area=20) * 2, 2: ITEM.format(dong="창천동", dep="1,000", rent=40, area=21)}
    calls = []

    def fake(url):
        p = int(url.split("pageNo=")[1].split("&")[0])
        calls.append(p)
        return page_xml.format(items=pages.get(p, ""), p=p)
    monkeypatch.setattr(public_data, "_fetch", fake)
    public_data._rent_cache.clear()
    deals = run(public_data.rent_deals("연립다세대", "11410", "202610"))
    assert calls == [1, 2] and len(deals) == 3 and deals[-1]["deposit"] == 1000


def test_diagnose_reports_parsed_and_throttles(monkeypatch):
    from zipfit import diagnose
    monkeypatch.setenv("KAKAO_REST_API_KEY", "kakao-secret")
    monkeypatch.setenv("DATA_GO_KR_KEY", "dgk-secret")

    def fake_get(path, params):
        return {kakao.WALK: KAKAO_DOC_WALK, kakao.TRANSIT: KAKAO_DOC_TRANSIT, kakao.ADDRESS: KAKAO_DOC_ADDRESS,
                kakao.KEYWORD: {"documents": [{"place_name": "신촌역", "x": "126.9369", "y": "37.5552"}]}}[path]
    building = {"response": {"header": {"resultCode": "00"}, "body": {"items": {"item": {
        "platPlc": "서울특별시 서대문구 신촌동 134", "mainPurpsCdNm": "교육연구시설", "useAprDay": "19700101", "totArea": "1000"}}}}}

    def fake_fetch(url):
        if "BldRgstHubService" in url:
            return json.dumps(building)
        if "OffiRent" in url:
            raise RuntimeError("data.go.kr 500: key=dgk-secret 오류")
        return RENT_XML.format(items=ITEM.format(dong="노고산동", dep="1,000", rent=50, area=20))
    monkeypatch.setattr(kakao, "_get", fake_get)
    monkeypatch.setattr(public_data, "_fetch", fake_fetch)
    monkeypatch.setattr(diagnose, "_last_run", 0.0)
    status, c = run(diagnose.run(today=date(2026, 12, 6)))
    assert status == 200
    assert c["kakao_walk"] == {"ok": True, "parsed": {"minutes": 65, "meters": 4025}}
    assert c["kakao_transit"]["ok"] and c["kakao_address"]["parsed"]["b_code"] == "4514013400"
    assert c["building_title"]["ok"] and c["building_title"]["parsed"]["main_purpose"] == "교육연구시설"
    r = c["rent_연립다세대"]
    assert r["ok"] and r["month"] == "202610" and r["normalized"] == "1/1" and "monthlyRent" in r["fields"]
    off = c["rent_오피스텔"]
    assert off["ok"] is False and "dgk-secret" not in off["error"] and "***" in off["error"]
    assert c["all_ok"] is False
    assert run(diagnose.run())[0] == 429   # 30초 안에 다시 부르면 실행하지 않음


def test_diagnose_shows_unexpected_shape(monkeypatch):
    from zipfit import diagnose
    monkeypatch.setenv("KAKAO_REST_API_KEY", "k")
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    monkeypatch.setattr(kakao, "_get", lambda path, params: {"status": "OK", "result": {}})
    monkeypatch.setattr(diagnose, "_last_run", 0.0)
    _, c = run(diagnose.run())
    assert c["kakao_walk"] == {"ok": False, "parsed": None, "status": "OK", "response_keys": ["result", "status"]}
    assert c["data_go_kr"]["error"] == "no_key"


def test_data_go_kr_403_bad_key_is_readable(monkeypatch):
    """실제로는 등록 안 된 키에 HTTP 403 + XML 본문이 온다 → 사용자에게 XML 대신 짧은 문구."""
    import io
    import urllib.error
    import pytest

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(DATA_GO_KR_BAD_KEY.encode()))
    monkeypatch.setattr(public_data.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError) as ei:
        public_data._fetch("https://apis.data.go.kr/x")
    assert str(ei.value) == "data.go.kr 인증 오류: 등록되지 않은 서비스키"


DATA_GO_KR_TIMEOUT_JSON = json.dumps({"OpenAPI_ServiceResponse": {"cmmMsgHeader": {
    "errMsg": "SERVICETIMEOUT_ERROR", "returnAuthMsg": "서비스 연결실패 에러", "returnReasonCode": "05"}}}, ensure_ascii=False)


def _fake_responses(monkeypatch, responses):
    """urlopen이 차례로 responses를 돌려준다: (상태코드, 본문). 200이 아니면 HTTPError."""
    import io
    import urllib.error
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        code, body = responses[len(calls)]
        calls.append(code)
        if code != 200:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body.encode()))
        return Resp(body.encode())
    monkeypatch.setattr(public_data.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(public_data.time, "sleep", lambda s: None)
    return calls


def test_data_go_kr_retries_timeout_and_empty_then_succeeds(monkeypatch):
    """실제로 건축HUB가 가끔 503 SERVICETIMEOUT_ERROR(JSON 본문)나 빈 응답을 준다 → 다시 물어서 성공."""
    calls = _fake_responses(monkeypatch, [(503, DATA_GO_KR_TIMEOUT_JSON), (200, ""), (200, '{"response": {}}')])
    assert public_data._fetch("https://apis.data.go.kr/x") == '{"response": {}}'
    assert calls == [503, 200, 200]


def test_data_go_kr_gives_up_with_transient_error(monkeypatch):
    import pytest
    calls = _fake_responses(monkeypatch, [(503, DATA_GO_KR_TIMEOUT_JSON)] * 5)
    with pytest.raises(public_data.TransientError):
        public_data._fetch("https://apis.data.go.kr/x")
    assert len(calls) == public_data.RETRIES


def test_data_go_kr_auth_error_is_not_retried(monkeypatch):
    import pytest
    calls = _fake_responses(monkeypatch, [(403, DATA_GO_KR_BAD_KEY)] * 3)
    with pytest.raises(RuntimeError) as ei:
        public_data._fetch("https://apis.data.go.kr/x")
    assert not isinstance(ei.value, public_data.TransientError) and len(calls) == 1
    # 200 + 포털 오류 XML(시간 초과 사유 코드 05)은 일시 오류로 본다
    with pytest.raises(public_data.TransientError):
        public_data._check_error_text(DATA_GO_KR_BAD_KEY.replace("<returnReasonCode>30", "<returnReasonCode>05"))


def test_building_title_is_cached_and_busy_message(monkeypatch):
    import server
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    monkeypatch.setenv("KAKAO_REST_API_KEY", "k")
    public_data._building_cache.clear()
    body = {"response": {"body": {"items": {"item": {"platPlc": "서울 마포구 노고산동 31-12", "mainPurpsCdNm": "다세대주택"}}}}}
    n = []
    monkeypatch.setattr(public_data, "_fetch", lambda url: n.append(1) or json.dumps(body))
    a = run(public_data.building_title("1144010700", "31", "12", False))
    b = run(public_data.building_title("1144010700", "31", "12", False))
    assert a == b and len(n) == 1   # 같은 주소는 12시간 같은 답

    def busy(url):
        raise public_data.TransientError("data.go.kr 503")
    public_data._building_cache.clear()
    monkeypatch.setattr(public_data, "_fetch", busy)
    monkeypatch.setattr(kakao, "_get", fake_kakao)
    building, note = run(server._lookup_building("서울 마포구 노고산동 31-12"))
    assert building is None and "잠시 응답하지 않아" in note and "Error" not in note
    public_data._building_cache.clear()


KAKAO_DOC_COORD2ADDRESS = {"meta": {"total_count": 1}, "documents": [{
    "road_address": {"address_name": "서울특별시 마포구 서강로11길 7", "region_1depth_name": "서울", "road_name": "서강로11길",
                     "underground_yn": "N", "main_building_no": "7", "sub_building_no": "", "building_name": "", "zone_no": "04066"},
    "address": {"address_name": "서울 마포구 창전동 2-38", "region_1depth_name": "서울", "region_2depth_name": "마포구",
                "region_3depth_name": "창전동", "mountain_yn": "N", "main_address_no": "2", "sub_address_no": "38"}}]}


def test_precheck_finds_address_from_room_location(monkeypatch):
    """매물 번호만 주면 매물 위치(좌표)로 주소를 찾아 건축물대장까지 조회한다. 사용자가 주소를 주면 그 주소를 쓴다."""
    import server
    assert kakao.parse_coord2address(KAKAO_DOC_COORD2ADDRESS) == {
        "jibun": "서울 마포구 창전동 2-38", "road": "서울특별시 마포구 서강로11길 7", "building_name": None}
    assert kakao.parse_coord2address({"documents": []}) is None
    monkeypatch.setenv("KAKAO_REST_API_KEY", "k")
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    monkeypatch.setattr(server, "store", RoomStore(api_url="http://invalid.local/api/rooms", snapshot=FIX))
    asked = []

    async def fake_get(path, params):
        asked.append((path, params.get("query")))
        if path == kakao.COORD2ADDRESS:
            return KAKAO_DOC_COORD2ADDRESS
        return {"documents": [{"address_name": params["query"], "x": "126.93", "y": "37.55", "address": {
            "address_name": params["query"], "b_code": "1144012000", "main_address_no": "2", "sub_address_no": "38", "mountain_yn": "N"}}]}

    async def fake_building(b_code, main_no, sub_no, mountain):
        return {"address": "서울특별시 마포구 창전동 2-38번지", "main_purpose": "단독주택", "etc_purpose": "다가구주택",
                "families": 9, "use_approval": "1996-05-31"}
    monkeypatch.setattr(kakao, "get", fake_get)
    monkeypatch.setattr(public_data, "building_title", fake_building)
    r = run(server.precheck_contract(room_id="L001"))
    t = r["display_text"]
    assert r["address"] == {"jibun": "서울 마포구 창전동 2-38", "road": "서울특별시 마포구 서강로11길 7", "from": "room_location"}
    assert "- 집 주소: 서울 마포구 창전동 2-38(서울특별시 마포구 서강로11길 7)" in t
    assert "주용도 단독주택(다가구주택), 가구 9, 사용승인 1996-05-31" in t and "추정" not in t
    assert t.endswith("계약서와 등기부등본에 이 주소가 그대로 적혀 있는지 확인하고 진행하세요.")
    assert asked[0][0] == kakao.COORD2ADDRESS and asked[1] == (kakao.ADDRESS, "서울 마포구 창전동 2-38")
    asked.clear()
    r2 = run(server.precheck_contract(room_id="L001", address="서울 마포구 노고산동 31-12"))
    assert "address" not in r2 and kakao.COORD2ADDRESS not in [a[0] for a in asked]   # 사용자가 준 주소가 우선
    assert "집 주소:" not in r2["display_text"]


def test_unreachable_hosts_are_skipped_for_a_while(monkeypatch):
    """플랫폼 안에서 바깥 API가 막혀 있으면: 첫 실패 뒤 1분 동안은 기다리지 않고 바로 실패 → 추정값으로 빨리 답한다."""
    import urllib.error
    import pytest
    n = {"kakao": 0, "data": 0}

    def blocked(req, timeout=None):
        n["kakao" if "kakao" in req.full_url else "data"] += 1
        raise urllib.error.URLError(TimeoutError("timed out"))
    monkeypatch.setattr(kakao.urllib.request, "urlopen", blocked)
    monkeypatch.setattr(public_data.urllib.request, "urlopen", blocked)
    monkeypatch.setattr(kakao, "_down_until", 0.0)
    monkeypatch.setattr(public_data, "_down_until", 0.0)
    monkeypatch.setattr(public_data.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("재시도하면 안 됨")))
    for _ in range(3):
        with pytest.raises(RuntimeError):
            kakao._get(kakao.KEYWORD, {"query": "x"})
        with pytest.raises(public_data.TransientError):
            public_data._fetch("https://apis.data.go.kr/x")
    assert n == {"kakao": 1, "data": 1}
    monkeypatch.setattr(kakao, "_down_until", 0.0)
    monkeypatch.setattr(public_data, "_down_until", 0.0)
