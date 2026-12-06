"""카카오톡 채널 챗봇(오픈빌더 스킬) ↔ Be My Agent 빌더 운영 엔드포인트 중계 서버.

흐름
  카카오톡 사용자 → 오픈빌더 블록(스킬 연결) → POST /kakao/skill (이 서버)
  → 빌더 엔드포인트 호출 (X-Session-Id = 카카오 사용자 ID 해시, 이전 대화 기억용)
  → 카카오톡 말풍선 형식으로 변환해 응답

두 가지 모드
  1) 콜백 모드: 오픈빌더 'AI 챗봇 콜백'이 승인되면 요청에 callbackUrl이 들어온다.
     즉시 useCallback 응답 → 에이전트 실행 → callbackUrl로 결과 전송(1분 안).
  2) 대체 모드(콜백 미승인): 스킬은 5초 안에 답해야 한다. 4초 안에 끝나면 바로 답하고,
     아니면 "결과 보기" 버튼을 보여 준 뒤 백그라운드에서 계속 실행해 결과를 보관한다.

환경 변수
  AGENT_ENDPOINT      https://{slug}.agent.be-myagent.ai/agent/v1/run
  AGENT_API_KEY       빌더 릴리즈에서 발급한 API 키
  AGENT_AUTH_HEADER   인증 헤더 이름 (기본 Authorization)
  AGENT_AUTH_SCHEME   헤더 값 접두어 (기본 Bearer, 없으면 빈 문자열)
  AGENT_INPUT_KEY     요청 본문에서 사용자 메시지를 넣을 키 (기본 input)
  AGENT_BODY_TEMPLATE 본문 형식이 더 복잡하면 JSON 문자열로 지정. __UTTERANCE__ 자리에 메시지가 들어감
  AGENT_OUTPUT_PATH   응답에서 답변 텍스트 위치(점 표기, 예: output.text). 비우면 흔한 키를 자동 탐색
  AGENT_TIMEOUT       콜백 모드 에이전트 대기 시간(초, 기본 50)
  SYNC_BUDGET         대체 모드에서 바로 답하기를 기다리는 시간(초, 기본 3.8)
  KAKAO_SKILL_SECRET  설정하면 오픈빌더 스킬 헤더 X-Skill-Secret 값이 같아야 처리
빌더 API의 정확한 요청·응답 형식은 빌더 [릴리즈] 화면의 API 안내로 확인한 뒤 위 값을 맞춘다.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

log = logging.getLogger("kakao_relay")
logging.basicConfig(level=logging.INFO)

MAX_BUBBLES = 3          # 스킬 응답 outputs 최대 개수
MAX_TEXT = 1000          # simpleText 최대 글자 수
RESULT_TTL = 600         # 대체 모드 결과 보관 시간(초)
SHOW_RESULT = "결과 보기"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


# ---------------- 빌더 에이전트 호출 ----------------

def session_id_for(kakao_user_id: str) -> str:
    return "kakao-" + hashlib.sha256(kakao_user_id.encode()).hexdigest()[:24]


def build_body(utterance: str) -> bytes:
    tmpl = env("AGENT_BODY_TEMPLATE")
    if tmpl:
        return tmpl.replace('"__UTTERANCE__"', json.dumps(utterance, ensure_ascii=False)).encode()
    return json.dumps({env("AGENT_INPUT_KEY", "input"): utterance}, ensure_ascii=False).encode()


def extract_text(data: Any) -> str:
    path = env("AGENT_OUTPUT_PATH")
    if path:
        cur = data
        for part in path.split("."):
            cur = cur[int(part)] if isinstance(cur, list) else cur[part]
        return str(cur)
    if isinstance(data, str):
        return data
    for key in ("output", "result", "text", "message", "answer", "content", "response", "data"):
        if isinstance(data, dict) and key in data:
            v = data[key]
            if isinstance(v, str):
                return v
            found = extract_text(v)
            if found:
                return found
    if isinstance(data, list) and data:
        return extract_text(data[-1])
    return ""


def call_agent_sync(utterance: str, session_id: str, timeout: float) -> str:
    endpoint = env("AGENT_ENDPOINT")
    if not endpoint:
        raise RuntimeError("AGENT_ENDPOINT가 설정되지 않았습니다.")
    headers = {"Content-Type": "application/json", "X-Session-Id": session_id}
    key = env("AGENT_API_KEY")
    if key:
        scheme = env("AGENT_AUTH_SCHEME", "Bearer")
        headers[env("AGENT_AUTH_HEADER", "Authorization")] = f"{scheme} {key}".strip()
    req = urllib.request.Request(endpoint, data=build_body(utterance), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw
    text = extract_text(data).strip()
    if not text:
        raise RuntimeError(f"응답에서 답변을 찾지 못했습니다: {raw[:200]}")
    return text


async def call_agent(utterance: str, session_id: str, timeout: float) -> str:
    return await asyncio.to_thread(call_agent_sync, utterance, session_id, timeout)


# ---------------- 카카오 응답 형식 ----------------

def strip_markdown(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    return text.strip()


def split_bubbles(text: str) -> list[str]:
    """빈 줄 기준 문단을 최대 3개 말풍선으로 나눈다. 추천 매물([1위] …)은 한 말풍선에 한 곳씩."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", strip_markdown(text)) if p.strip()]
    if not paras:
        return ["(빈 응답)"]
    card_idx = [i for i, p in enumerate(paras) if re.match(r"^\[\d+위\]", p)]
    groups: list[list[str]] = []
    if 1 <= len(card_idx) <= MAX_BUBBLES:
        bounds = card_idx + [len(paras)]
        for n, start in enumerate(card_idx):
            groups.append(paras[start:bounds[n + 1]])
        groups[0] = paras[:card_idx[0]] + groups[0]
    else:
        # 일반 텍스트: 글자 수가 고르게 되도록 순서대로 묶는다
        total = sum(len(p) for p in paras)
        target = max(200, total / MAX_BUBBLES)
        cur: list[str] = []
        for p in paras:
            if cur and (sum(len(x) for x in cur) + len(p) > target) and len(groups) < MAX_BUBBLES - 1:
                groups.append(cur)
                cur = []
            cur.append(p)
        groups.append(cur)
    bubbles = []
    for g in groups[:MAX_BUBBLES]:
        b = "\n\n".join(g)
        if len(b) > MAX_TEXT:
            b = b[: MAX_TEXT - 2] + "…"
        bubbles.append(b)
    return bubbles


def quick_replies(text: str) -> list[dict[str, str]]:
    if "[1위]" not in text:
        return []
    return [
        {"label": "1위 자세히", "action": "message", "messageText": "1위 방 자세히 알려줘"},
        {"label": "계약 전 확인", "action": "message", "messageText": "1위 방 계약 전에 뭘 확인해야 해?"},
        {"label": "조건 바꾸기", "action": "message", "messageText": "조건을 바꿔서 다시 찾아줘"},
    ]


def skill_response(text: str, extra_replies: list[dict[str, str]] | None = None) -> dict[str, Any]:
    tpl: dict[str, Any] = {"outputs": [{"simpleText": {"text": b}} for b in split_bubbles(text)]}
    qr = (extra_replies or []) + quick_replies(text)
    if qr:
        tpl["quickReplies"] = qr[:10]
    return {"version": "2.0", "template": tpl}


SHOW_RESULT_REPLY = [{"label": SHOW_RESULT, "action": "message", "messageText": SHOW_RESULT}]

# ---------------- 대체 모드 결과 보관 ----------------

_jobs: dict[str, dict[str, Any]] = {}     # session_id → {task, text, error, at}
_background: set[asyncio.Task] = set()


def _cleanup() -> None:
    now = time.time()
    for k in [k for k, v in _jobs.items() if now - v["at"] > RESULT_TTL]:
        _jobs.pop(k, None)


async def _run_job(session_id: str, utterance: str) -> None:
    job = _jobs[session_id]
    try:
        job["text"] = await call_agent(utterance, session_id, float(env("AGENT_TIMEOUT", "50")))
    except Exception as e:  # noqa: BLE001
        log.exception("agent call failed")
        job["error"] = str(e)
    job["at"] = time.time()


def _spawn(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    _background.add(t)
    t.add_done_callback(_background.discard)
    return t


# ---------------- 콜백 전송 ----------------

def post_callback_sync(url: str, payload: dict[str, Any]) -> int:
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


async def _callback_job(callback_url: str, session_id: str, utterance: str) -> None:
    try:
        text = await call_agent(utterance, session_id, float(env("AGENT_TIMEOUT", "50")))
        payload = skill_response(text)
    except Exception as e:  # noqa: BLE001
        log.exception("agent call failed (callback mode)")
        payload = skill_response(f"방을 찾는 중에 문제가 생겼어요. 잠시 후 다시 말씀해 주세요. ({type(e).__name__})")
    try:
        await asyncio.to_thread(post_callback_sync, callback_url, payload)
    except Exception:  # noqa: BLE001
        log.exception("callback post failed")


# ---------------- 라우트 ----------------

async def kakao_skill(request: Request) -> JSONResponse:
    secret = env("KAKAO_SKILL_SECRET")
    if secret and request.headers.get("x-skill-secret") != secret:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    body = await request.json()
    ureq = body.get("userRequest") or {}
    utterance = (ureq.get("utterance") or "").strip()
    user_id = ((ureq.get("user") or {}).get("id")) or "anonymous"
    sid = session_id_for(user_id)
    callback_url = ureq.get("callbackUrl")
    _cleanup()

    if not utterance:
        return JSONResponse(skill_response("원하는 조건을 말씀해 주세요. 예: 서울대까지 35분 이내, 보증금 1000 이하"))

    # 1) 콜백 모드
    if callback_url:
        _spawn(_callback_job(callback_url, sid, utterance))
        return JSONResponse({"version": "2.0", "useCallback": True,
                             "data": {"text": "조건에 맞는 방을 찾고 있어요. 잠시만 기다려 주세요!"}})

    # 2) 대체 모드: '결과 보기'
    if utterance == SHOW_RESULT:
        job = _jobs.get(sid)
        if not job:
            return JSONResponse(skill_response("보관된 결과가 없어요. 찾고 싶은 조건을 다시 말씀해 주세요."))
        if job.get("text"):
            _jobs.pop(sid, None)
            return JSONResponse(skill_response(job["text"]))
        if job.get("error"):
            _jobs.pop(sid, None)
            return JSONResponse(skill_response("방을 찾는 중에 문제가 생겼어요. 조건을 다시 말씀해 주세요."))
        return JSONResponse(skill_response("아직 찾는 중이에요. 몇 초 뒤에 다시 눌러 주세요.", SHOW_RESULT_REPLY))

    _jobs[sid] = {"text": None, "error": None, "at": time.time()}
    task = _spawn(_run_job(sid, utterance))
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=float(env("SYNC_BUDGET", "3.8")))
    except asyncio.TimeoutError:
        return JSONResponse(skill_response("조건에 맞는 방을 찾는 중이에요. 10초쯤 뒤 아래 '결과 보기'를 눌러 주세요.",
                                           SHOW_RESULT_REPLY))
    job = _jobs.pop(sid, {})
    if job.get("text"):
        return JSONResponse(skill_response(job["text"]))
    return JSONResponse(skill_response("방을 찾는 중에 문제가 생겼어요. 잠시 후 다시 말씀해 주세요."))


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "agent_endpoint_set": bool(env("AGENT_ENDPOINT"))})


app = Starlette(routes=[
    Route("/kakao/skill", kakao_skill, methods=["POST"]),
    Route("/healthz", healthz, methods=["GET"]),
])

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(env("PORT", "8000")))
