"""서버리스(Vercel)용 최소 MCP Streamable HTTP 처리기.

공식 SDK의 세션 매니저는 앱 시작(lifespan) 때 백그라운드 작업을 띄워야 해서 서버리스에서 불안정하다.
여기서는 요청 하나를 받아 JSON 하나로 답하는 무상태 방식만 구현한다(Streamable HTTP의 application/json 응답).
도구 목록과 실행은 MCPServer 객체의 list_tools / call_tool을 그대로 쓰므로 Docker 버전과 결과가 같다.
"""
from __future__ import annotations

import json
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

KNOWN_VERSIONS = ["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28"]


def _err(id_: Any, code: int, msg: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}


async def _handle_one(server, msg: dict) -> dict | None:
    method, id_ = msg.get("method"), msg.get("id")
    params = msg.get("params") or {}
    if id_ is None:  # 알림(notifications/*)에는 답하지 않는다
        return None
    try:
        if method == "initialize":
            want = params.get("protocolVersion")
            version = want if want in KNOWN_VERSIONS else KNOWN_VERSIONS[-1]
            return {"jsonrpc": "2.0", "id": id_, "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": server.name, "title": getattr(server, "title", None) or server.name,
                               "version": getattr(server, "version", None) or "1.0.0"},
                "instructions": getattr(server, "instructions", None) or "",
            }}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": id_, "result": {}}
        if method == "tools/list":
            tools = await server.list_tools()
            return {"jsonrpc": "2.0", "id": id_, "result": {
                "tools": [t.model_dump(by_alias=True, exclude_none=True, mode="json") for t in tools]}}
        if method == "tools/call":
            res = await server.call_tool(params.get("name", ""), params.get("arguments") or {})
            d = res.model_dump(by_alias=True, exclude_none=True, mode="json")
            out = {k: d[k] for k in ("content", "structuredContent", "isError") if k in d}
            return {"jsonrpc": "2.0", "id": id_, "result": out}
        if method in ("resources/list", "prompts/list"):
            key = method.split("/")[0]
            return {"jsonrpc": "2.0", "id": id_, "result": {key: []}}
        return _err(id_, -32601, f"Method not found: {method}")
    except Exception as e:  # noqa: BLE001
        return _err(id_, -32603, f"{type(e).__name__}: {e}")


def make_endpoint(server):
    async def endpoint(request: Request) -> Response:
        if request.method != "POST":
            return Response(status_code=405, headers={"Allow": "POST"})
        try:
            body = json.loads(await request.body() or b"null")
        except json.JSONDecodeError:
            return JSONResponse(_err(None, -32700, "Parse error"), status_code=400)
        if isinstance(body, list):
            outs = [o for o in [await _handle_one(server, m) for m in body if isinstance(m, dict)] if o]
            return JSONResponse(outs) if outs else Response(status_code=202)
        if not isinstance(body, dict):
            return JSONResponse(_err(None, -32600, "Invalid Request"), status_code=400)
        out = await _handle_one(server, body)
        return JSONResponse(out) if out else Response(status_code=202)
    return endpoint
