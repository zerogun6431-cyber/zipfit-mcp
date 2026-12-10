"""/chat 대화 공유 저장소 (팀원끼리 서로의 시험 대화를 보기).

- Upstash Redis REST(= Vercel 마켓플레이스 'Upstash for Redis' / 예전 Vercel KV)를 쓴다.
  환경 변수 KV_REST_API_URL + KV_REST_API_TOKEN 또는 UPSTASH_REDIS_REST_URL + UPSTASH_REDIS_REST_TOKEN.
  Vercel에서 저장소를 프로젝트에 연결하면 이 변수들이 자동으로 들어간다.
- 변수가 없으면 공유는 꺼지고, /chat은 브라우저 저장만 한다.
- 대화는 해시 하나(zipfit:chat:v1)에 세션 ID를 키로 JSON 한 덩어리씩 넣는다.
"""
from __future__ import annotations

import json
import os
import urllib.request

KEY = "zipfit:chat:v1"
MAX_TURNS = 300
MAX_TEXT = 20000


def _conf() -> tuple[str, str] | None:
    url = (os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL") or "").strip().rstrip("/")
    tok = (os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN") or "").strip()
    return (url, tok) if url and tok else None


def enabled() -> bool:
    return _conf() is not None


def _cmd(*args):
    url, tok = _conf()  # type: ignore[misc]
    req = urllib.request.Request(url, data=json.dumps(list(args)).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read().decode("utf-8"))
    if "error" in d:
        raise RuntimeError(d["error"])
    return d.get("result")


def _clean_tools(raw) -> list:
    """AI 턴에 붙은 도구 호출 기록만 정해진 모양으로 남긴다(최대 10개)."""
    out = []
    for tc in list(raw or [])[:10]:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name", ""))[:80]
        if not name:
            continue
        try:
            inp = tc.get("input")
            inp = inp if isinstance(inp, str) else json.dumps(inp or {}, ensure_ascii=False)
        except (TypeError, ValueError):
            inp = ""
        out.append({"name": name, "input": str(inp)[:2000],
                    "output": str(tc.get("output", ""))[:2000],
                    "error": (str(tc.get("error", ""))[:200] if tc.get("error") else None)})
    return out


def clean(conv: dict) -> dict | None:
    """브라우저가 보낸 대화를 정해진 모양으로만 남긴다."""
    try:
        sid = str(conv["sid"]).strip()[:80]
        if not sid:
            return None
        turns = []
        for t in list(conv.get("turns") or [])[:MAX_TURNS]:
            role = t.get("role")
            if role not in ("user", "ai", "err"):
                continue
            item = {"role": role, "text": str(t.get("text", ""))[:MAX_TEXT], "at": str(t.get("at", ""))[:40]}
            if role == "ai":
                try:
                    item["seconds"] = round(float(t.get("seconds", 0)), 1)
                except (TypeError, ValueError):
                    item["seconds"] = 0
                tools = _clean_tools(t.get("tools"))
                if tools:
                    item["tools"] = tools
            turns.append(item)
        if not turns:
            return None
        return {"sid": sid, "host": str(conv.get("host", ""))[:120], "started": str(conv.get("started", ""))[:40],
                "author": str(conv.get("author", "")).strip()[:20] or "이름 없음",
                "name": str(conv.get("name", "")).strip()[:50], "turns": turns}
    except (KeyError, TypeError, AttributeError):
        return None


def save(conv: dict) -> None:
    _cmd("HSET", KEY, conv["sid"], json.dumps(conv, ensure_ascii=False))


def summaries() -> list[dict]:
    flat = _cmd("HGETALL", KEY) or []
    out = []
    for i in range(0, len(flat) - 1, 2):
        try:
            c = json.loads(flat[i + 1])
        except (TypeError, ValueError):
            continue
        users = [t for t in c.get("turns", []) if t.get("role") == "user"]
        out.append({"sid": c.get("sid"), "author": c.get("author", ""), "started": c.get("started", ""),
                    "host": c.get("host", ""), "name": c.get("name", ""),
                    "first": (users[0]["text"][:80] if users else ""), "n": len(users)})
    out.sort(key=lambda x: (x["started"], x["sid"] or ""), reverse=True)
    return out


def get(sid: str) -> dict | None:
    raw = _cmd("HGET", KEY, sid[:80])
    return json.loads(raw) if raw else None


def delete(sid: str) -> None:
    _cmd("HDEL", KEY, sid[:80])
