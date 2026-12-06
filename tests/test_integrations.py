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
