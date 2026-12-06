"""중계 서버 통합 테스트: 가짜 빌더 엔드포인트와 가짜 카카오 콜백 수신기를 띄워 확인한다.
실행: cd kakao_relay && python -m pytest -q
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

AGENT_PORT, CB_PORT, RELAY_PORT = 18790, 18792, 18791
SAMPLE_ANSWER = (
    "서울대학교까지 35분 이내 조건으로 후보 25곳을 확인했어요.\n\n"
    "[1위] 신림역 도보 4분 원룸\n· 월 실지출 51.7만 원\n\n"
    "[2위] 봉천역 도보 6분 원룸\n· 월 실지출 53.0만 원\n\n"
    "[3위] 낙성대역 도보 5분 원룸\n· 월 실지출 55.2만 원\n\n"
    "※ 지금 보여드리는 매물은 시연용 샘플 데이터예요."
)
received: dict = {"agent": [], "callback": []}


async def fake_agent(request: Request):
    body = await request.json()
    received["agent"].append({"body": body, "session": request.headers.get("x-session-id"),
                              "auth": request.headers.get("authorization")})
    delay = 6.0 if "느리게" in body.get("input", "") else 0.2
    import asyncio
    await asyncio.sleep(delay)
    return JSONResponse({"output": SAMPLE_ANSWER, "session_id": request.headers.get("x-session-id")})


async def fake_callback(request: Request):
    received["callback"].append(await request.json())
    return JSONResponse({"status": "SUCCESS"})


def serve(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            return server
        time.sleep(0.1)
    raise RuntimeError("server did not start")


@pytest.fixture(scope="module", autouse=True)
def servers():
    os.environ.update({"AGENT_ENDPOINT": f"http://127.0.0.1:{AGENT_PORT}/agent/v1/run",
                       "AGENT_API_KEY": "k-test", "SYNC_BUDGET": "2.0", "AGENT_TIMEOUT": "20"})
    import app as relay
    s1 = serve(Starlette(routes=[Route("/agent/v1/run", fake_agent, methods=["POST"])]), AGENT_PORT)
    s2 = serve(Starlette(routes=[Route("/cb", fake_callback, methods=["POST"])]), CB_PORT)
    s3 = serve(relay.app, RELAY_PORT)
    yield
    for s in (s1, s2, s3):
        s.should_exit = True


def skill(utterance: str, user="user-1", callback: str | None = None) -> dict:
    ureq = {"utterance": utterance, "user": {"id": user, "type": "botUserKey"}}
    if callback:
        ureq["callbackUrl"] = callback
    req = urllib.request.Request(f"http://127.0.0.1:{RELAY_PORT}/kakao/skill",
                                 data=json.dumps({"userRequest": ureq}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=10) as r:
        out = json.loads(r.read())
    out["_elapsed"] = time.time() - t0
    return out


def test_sync_fast_answer_is_split_into_bubbles():
    r = skill("서울대까지 35분, 보증금 1000 이하")
    outs = r["template"]["outputs"]
    assert len(outs) == 3
    assert outs[0]["simpleText"]["text"].startswith("서울대학교까지")       # 머리말은 1위와 같은 말풍선
    assert "[1위]" in outs[0]["simpleText"]["text"]
    assert "[3위]" in outs[2]["simpleText"]["text"] and "시연용 샘플" in outs[2]["simpleText"]["text"]
    assert any(q["label"] == "1위 자세히" for q in r["template"]["quickReplies"])
    last = received["agent"][-1]
    assert last["session"].startswith("kakao-") and "user-1" not in last["session"]  # 사용자 ID는 해시로만 전달
    assert last["auth"] == "Bearer k-test" and last["body"] == {"input": "서울대까지 35분, 보증금 1000 이하"}


def test_sync_slow_answer_uses_show_result_button():
    r = skill("느리게 찾아줘", user="user-2")
    assert r["_elapsed"] < 5                                                   # 카카오 5초 제한 안에 응답
    assert r["template"]["quickReplies"][0]["messageText"] == "결과 보기"
    r2 = skill("결과 보기", user="user-2")
    assert "아직 찾는 중" in r2["template"]["outputs"][0]["simpleText"]["text"]
    time.sleep(5)
    r3 = skill("결과 보기", user="user-2")
    assert "[1위]" in r3["template"]["outputs"][0]["simpleText"]["text"]


def test_callback_mode():
    cb = f"http://127.0.0.1:{CB_PORT}/cb"
    r = skill("고려대 30분 이내", user="user-3", callback=cb)
    assert r["useCallback"] is True and r["_elapsed"] < 1
    for _ in range(50):
        if received["callback"]:
            break
        time.sleep(0.1)
    payload = received["callback"][-1]
    assert payload["version"] == "2.0" and len(payload["template"]["outputs"]) == 3
