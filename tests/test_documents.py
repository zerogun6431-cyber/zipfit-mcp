import asyncio
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from zipfit import documents  # noqa: E402
from zipfit.rooms import RoomStore  # noqa: E402
from zipfit.search import room_detail  # noqa: E402

FIX = ROOT / "tests" / "fixture_rooms.json"
TODAY = date(2026, 12, 7)


def run(c):
    return asyncio.run(c)


def store():
    return RoomStore(api_url="http://invalid.local/api/rooms", snapshot=FIX)


def room(rid):
    return run(store().get(rid))


def server_with_fixture(monkeypatch):
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    import server
    monkeypatch.setattr(server, "store", store())
    return server


def test_kind_names_and_aliases():
    assert documents.normalize_kind("방 비교") == "방 비교"
    assert documents.normalize_kind("문의") == "중개사 문의"
    assert documents.normalize_kind("가격 협상") == "가격 조정"
    assert documents.normalize_kind("퇴실통보") == "퇴실 통보"
    assert documents.normalize_kind("보증금 반환 요청") == "보증금 반환"
    assert documents.normalize_kind("시") is None


def test_inquiry_fits_the_room_and_get_room_uses_it():
    q6 = documents.inquiry_questions(room("L006"))      # 관리비 정보 없음
    assert "관리비는 매달 얼마이고, 무엇이 포함되나요?" in q6
    assert any("습기·곰팡이" in q for q in documents.inquiry_questions(room("L004")))   # 반지하
    assert any("전세보증보험" in q for q in documents.inquiry_questions(room("L005")))  # 전세
    assert not any("습기" in q or "전세보증보험" in q for q in q6)
    d = run(room_detail(store(), "L006", today=TODAY))
    assert d["inquiry_message"] == documents.inquiry_text(room("L006"))


def test_compare_rooms_summary(monkeypatch):
    server = server_with_fixture(monkeypatch)
    r = run(server.write_document(kind="방 비교", room_ids=["L001", "L003", "L006"], place="연세대"))
    assert r["ok"] and r["kind"] == "방 비교" and r["room_ids"] == ["L001", "L003", "L006"]
    t = r["display_text"]
    assert t.startswith("방 3곳 비교 요약(연세대학교 기준)")
    assert "- 매달 가장 적게 나가는 방: L001, L006(60만원)" in t          # 같으면 둘 다
    assert "- 보증금이 가장 적은 방: L001, L006(500만원)" in t
    assert "- 가장 넓은 방: L003(7평)" in t
    assert "L006 720만원+관리비" in t and "이동 시간은 직선거리 추정" in t
    assert run(server.write_document(kind="방 비교", room_ids=["L001", "L003", "L006"], place="연세대"))["display_text"] == t
    one = run(server.write_document(kind="비교", room_ids=["L001"]))
    assert one["ok"] is False and one["error"] == "need_rooms"
    missing = run(server.write_document(kind="방 비교", room_ids=["L001", "L999"]))
    assert missing["error"] == "not_found" and "L999" in missing["display_text"]


def test_price_request_uses_market_only_when_it_helps():
    r1 = room("L001")
    pricey = {"ok": True, "count": 8, "deal": "월세", "scope": "연희동", "verdict": "비싼 편",
              "median_deposit": 500, "median_rent": 45, "median_value": 47.5}
    d = documents.price_request(r1, None, 45, pricey)
    assert "월세 거래 중앙값이 보증금 500만원 · 월세 45만원이었어요." in d["message"]
    assert "월세를 45만원으로 맞춰 주실 수 있을까요?" in d["message"]
    cheap = dict(pricey, verdict="싼 편")
    d2 = documents.price_request(r1, None, None, cheap)
    assert "중앙값" not in d2["message"] and any("이미 싼 편" in n for n in d2["notes"])
    assert "도배나 청소라도" in d2["message"]
    d3 = documents.price_request(r1, None, 55, None)
    assert any("같거나 높아요" in n for n in d3["notes"])
    d4 = documents.price_request(r1, None, 45, {"ok": False})
    assert any("불러오지 못해" in n for n in d4["notes"])


def test_price_request_from_server_without_key(monkeypatch):
    server = server_with_fixture(monkeypatch)
    r = run(server.write_document(kind="가격 조정", room_ids=["L003"], desired_deposit_manwon=500, desired_rent_manwon=50))
    assert r["ok"] and "보증금 500만원, 월세 50만원으로 맞춰 주실 수 있을까요?" in r["message"]
    assert run(server.write_document(kind="가격 조정"))["error"] == "need_room"


def test_document_request_adds_insurance_for_big_deposit():
    small = documents.document_request(room("L001"))
    big = documents.document_request(room("L005"))
    assert "전세보증보험" not in small["message"] and "6. 전세보증보험" in big["message"]
    assert documents.document_request(None)["message"].startswith("안녕하세요, 계약 전에")


def test_contract_summary():
    s = documents.contract_summary(room("L001"), None, None, None, "2027-02-20", "2027-01-10", 12,
                                   ["입주 전 도배"], TODAY)
    t = s["display_text"]
    assert "3. 기간: 2027-02-20 입주 ~ 2028-02-19 만료(12개월)" in t
    assert "2027-02-09 전월세 신고 마감" in t and "월세 50만원 보내는 날(매달)" in t
    assert "5. 계약서에 넣은 특약·약속\n   - 입주 전 도배" in t and "6. 꼭 보관할 것" in t
    no_date = documents.contract_summary(room("L001"), None, None, None, None, None, 12, None, TODAY)
    assert "입주일을 알려 주시면" in no_date["display_text"] and "4. 꼭 보관할 것" in no_date["display_text"]
    assert documents.contract_summary(None, None, None, None, None, None, 12, None, TODAY)["error"] == "need_input"


def test_landlord_messages():
    end = date(2028, 2, 19)
    early = documents.leave_notice(end, 500, TODAY)
    assert "계약 만료일(2028-02-19)" in early["message"] and "보증금 500만원을" in early["message"]
    assert "2027-12-19)까지" in early["notes"][0]
    late = documents.leave_notice(end, 500, date(2028, 1, 5))
    assert "묵시적 갱신" in late["notes"][0]
    before = documents.deposit_return(end, 500, TODAY)
    after = documents.deposit_return(date(2026, 11, 30), 500, TODAY)
    assert "돌려받으려고 해요" in before["message"] and "임차권등기명령" in before["notes"][0]
    assert "아직 보증금 500만원을 돌려받지 못했어요" in after["message"] and any("132" in n for n in after["notes"])
    rep = documents.repair_request("보일러 온수가 안 나와요", "2027-03-02")
    assert "2027-03-02부터 이런 문제가 있어요: 보일러 온수가 안 나와요" in rep["message"]
    assert documents.repair_request("  ", None)["error"] == "need_issue"
    assert documents.contract_end(None, "2027-02-20", 12) == end
    assert documents.contract_end("2028-03-01", "2027-02-20", 12) == date(2028, 3, 1)
    assert documents.contract_end(None, None, 12) is None


def test_server_routes_every_kind_and_keeps_kakao_format(monkeypatch):
    server = server_with_fixture(monkeypatch)
    calls = {
        "방 비교": dict(room_ids=["L001", "L003"]),
        "중개사 문의": dict(room_ids=["L006"]),
        "가격 조정": dict(room_ids=["L001"], desired_rent_manwon=45),
        "서류 요청": dict(room_ids=["L001"]),
        "계약 요약": dict(room_ids=["L001"], move_in_date="2027-02-20"),
        "수리 요청": dict(issue="창문이 안 닫혀요"),
        "퇴실 통보": dict(room_ids=["L001"], move_in_date="2027-02-20"),
        "보증금 반환": dict(deposit_manwon=500, contract_end_date="2028-02-19"),
    }
    for kind, kw in calls.items():
        r = run(server.write_document(kind=kind, **kw))
        assert r["ok"], (kind, r)
        assert r["kind"] == kind
        t = r["display_text"]
        assert "**" not in t and "|" not in t and not t.startswith("#"), kind   # 카톡: 표·제목·굵게 없음
    bad = run(server.write_document(kind="아무거나"))
    assert bad["error"] == "unknown_kind" and "보증금 반환" in bad["display_text"]
    assert run(server.write_document(kind="퇴실 통보"))["error"] == "need_end"
