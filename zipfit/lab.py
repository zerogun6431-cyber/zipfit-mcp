"""지시문 시험장 (/lab) — 빌더 '집핏' 에이전트와 같은 구조를 빌더 밖에서 돌려 본다.

빌더 구조:  채팅 입력 → 에이전트(claude-sonnet-5-5 + 지시문, 도구 = MCP 서버) + 세션 컨텍스트 → 채팅 출력
여기서도:  /lab 입력 → Anthropic Messages API(같은 모델 + 붙여 넣은 지시문, 도구 = 같은 MCP 서버) + 대화 기록 → 답

- 빌더의 기존 에이전트·릴리즈·MCP는 건드리지 않는다. 도구는 MCP 서버를 읽기만 하는 호출(tools/list, tools/call)이다.
- 대화 기록은 빌더 세션 컨텍스트처럼 '글만' 넘긴다(이전 턴의 도구 호출·결과는 남기지 않음). 기록은 브라우저가 들고 있다.
- 지시문은 저장소에 두지 않는다. 페이지에서 붙여 넣고, 요청마다 함께 보낸다.
- 필요한 환경 변수: ANTHROPIC_API_KEY(필수), LAB_PASSCODE(필수, 없으면 CHAT_PASSCODE). 선택: LAB_MODEL, LAB_TEMPERATURE,
  LAB_MCP_DEV, LAB_MCP_HOSTED(부를 수 있는 MCP 주소는 이 두 개뿐).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

from zipfit.chat_page import MD_JS

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"          # 빌더 '집핏' 에이전트 카드의 모델
MCP_SERVERS = {                             # 이름 → 주소. 이 밖의 주소는 부르지 않는다.
    "dev": ("zipfit-dev (빌더 밖, 팀원 Vercel)", "LAB_MCP_DEV", "https://zipfit-sigma.vercel.app/mcp"),
    "hosted": ("zipfit (빌더 hosted)", "LAB_MCP_HOSTED", "https://zipfit.mcp.be-myagent.ai/mcp"),
}
MAX_STEPS = 8            # 한 턴에 모델을 부르는 최대 횟수(도구 호출 왕복 포함)
TURN_BUDGET = 52.0       # 초. Vercel 함수 제한(60초) 안에서 끝낸다.
TOOL_TEXT_MAX = 30000    # 도구 결과를 모델에 넘길 때 최대 글자 수
_tools_cache: dict[str, tuple[float, list]] = {}


class LabError(Exception):
    pass


def mcp_url(name: str) -> str | None:
    if name not in MCP_SERVERS:
        return None
    _, env, default = MCP_SERVERS[name]
    return (os.environ.get(env) or default).strip()


def passcode() -> str:
    return (os.environ.get("LAB_PASSCODE") or os.environ.get("CHAT_PASSCODE") or "").strip()


# ---------------------------------------------------------------- MCP (streamable HTTP, JSON-RPC)

def parse_rpc(raw: str, ctype: str, want_id) -> dict | None:
    """JSON 또는 SSE(text/event-stream) 응답에서 id가 맞는 JSON-RPC 메시지를 꺼낸다."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if "text/event-stream" in (ctype or "") or raw.startswith(("event:", "data:")):
        found = None
        for line in raw.splitlines():
            if not line.startswith("data:"):
                continue
            try:
                obj = json.loads(line[5:].strip())
            except ValueError:
                continue
            if isinstance(obj, dict) and (want_id is None or obj.get("id") == want_id):
                found = obj
        return found
    obj = json.loads(raw)
    if isinstance(obj, list):
        obj = next((o for o in obj if isinstance(o, dict) and o.get("id") == want_id), None)
    return obj


class McpClient:
    def __init__(self, url: str, timeout: float = 20.0):
        self.url, self.timeout, self.session, self._id = url, timeout, None, 0

    def _post(self, method: str, params: dict | None = None, notify: bool = False):
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notify:
            self._id += 1
            payload["id"] = self._id
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": "2025-06-18"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                self.session = r.headers.get("mcp-session-id") or self.session
                raw = r.read().decode("utf-8", "replace")
                ctype = r.headers.get("content-type", "")
        except urllib.error.HTTPError as e:
            raise LabError(f"MCP 서버가 HTTP {e.code}로 답했어요 ({method}).") from None
        except Exception as e:  # noqa: BLE001
            raise LabError(f"MCP 서버에 연결하지 못했어요 ({type(e).__name__}).") from None
        if notify:
            return None
        obj = parse_rpc(raw, ctype, payload["id"])
        if obj is None:
            raise LabError(f"MCP 응답을 읽지 못했어요 ({method}).")
        if obj.get("error"):
            raise LabError(f"MCP 오류: {str(obj['error'].get('message', obj['error']))[:200]}")
        return obj.get("result") or {}

    def open(self):
        self._post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "zipfit-lab", "version": "1"}})
        try:
            self._post("notifications/initialized", notify=True)
        except LabError:
            pass
        return self

    def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        for _ in range(5):
            res = self._post("tools/list", {"cursor": cursor} if cursor else {})
            tools += res.get("tools") or []
            cursor = res.get("nextCursor")
            if not cursor:
                break
        return tools

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        res = self._post("tools/call", {"name": name, "arguments": args or {}})
        parts = []
        for c in res.get("content") or []:
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            else:
                parts.append(json.dumps(c, ensure_ascii=False))
        if not parts and res.get("structuredContent") is not None:
            parts.append(json.dumps(res["structuredContent"], ensure_ascii=False))
        return "\n".join(parts), bool(res.get("isError"))


def to_claude_tools(mcp_tools: list[dict]) -> list[dict]:
    out = []
    for t in mcp_tools:
        schema = t.get("inputSchema") or {"type": "object", "properties": {}}
        if schema.get("type") != "object":
            schema = {"type": "object", "properties": {}}
        out.append({"name": t["name"], "description": (t.get("description") or "")[:4000], "input_schema": schema})
    return out


def tool_summary(mcp_name: str, full: bool = False) -> dict:
    """MCP 서버의 도구 이름과 인자 이름(지시문의 인자 이름이 맞는지 확인용). 읽기만 한다."""
    url = mcp_url(mcp_name)
    if not url:
        return {"ok": False, "error": "알 수 없는 MCP 서버예요."}
    try:
        tools = McpClient(url).open().list_tools()
    except LabError as e:
        return {"ok": False, "error": str(e), "mcp": mcp_name}
    out = []
    for t in tools:
        sch = t.get("inputSchema") or {}
        item = {"name": t.get("name"), "params": sorted((sch.get("properties") or {}).keys()),
                "required": sch.get("required") or []}
        if full:
            item["description"] = t.get("description") or ""
            item["schema"] = sch.get("properties") or {}
        out.append(item)
    return {"ok": True, "mcp": mcp_name, "url": url, "tools": out}


# ---------------------------------------------------------------- 대화 기록 → messages

def build_messages(history: list, message: str) -> list[dict]:
    """빌더 세션 컨텍스트처럼 글만 남은 기록을 Messages API 형식으로. 같은 역할이 이어지면 합친다."""
    msgs: list[dict] = []
    for h in (history or [])[-40:]:
        if not isinstance(h, dict):
            continue
        role = "assistant" if h.get("role") == "assistant" else "user"
        text = str(h.get("text") or "").strip()[:8000]
        if not text:
            continue
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n\n" + text
        else:
            msgs.append({"role": role, "content": text})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    if msgs and msgs[-1]["role"] == "user":
        msgs[-1]["content"] += "\n\n" + message
    else:
        msgs.append({"role": "user", "content": message})
    return msgs


# ---------------------------------------------------------------- Anthropic

def _claude(key: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(ANTHROPIC_URL, data=json.dumps(body).encode(), method="POST", headers={
        "Content-Type": "application/json", "x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req, timeout=max(5.0, timeout)) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        raise LabError(f"Anthropic API가 HTTP {e.code}로 답했어요. {msg[:200]}".strip()) from None
    except Exception as e:  # noqa: BLE001
        raise LabError(f"Anthropic API에 연결하지 못했어요 ({type(e).__name__}).") from None


def run_turn(system: str, history: list, message: str, mcp_name: str) -> dict:
    t0 = time.time()
    key = (os.environ.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        return {"ok": False, "error": "서버에 ANTHROPIC_API_KEY 가 없어요. Vercel 환경 변수에 넣고 다시 배포해 주세요."}
    url = mcp_url(mcp_name)
    if not url:
        return {"ok": False, "error": "알 수 없는 MCP 서버예요."}
    model = (os.environ.get("LAB_MODEL") or DEFAULT_MODEL).strip()
    trace: list[dict] = []
    usage = {"input": 0, "output": 0}
    try:
        client = McpClient(url).open()
        cached = _tools_cache.get(url)
        if cached and time.time() - cached[0] < 300:
            tools = cached[1]
        else:
            tools = to_claude_tools(client.list_tools())
            _tools_cache[url] = (time.time(), tools)
        messages = build_messages(history, message)
        body: dict = {"model": model, "max_tokens": 2048, "system": system, "messages": messages, "tools": tools}
        temp = (os.environ.get("LAB_TEMPERATURE") or "").strip()
        if temp:
            body["temperature"] = float(temp)
        for _step in range(MAX_STEPS):
            left = TURN_BUDGET - (time.time() - t0)
            if left < 4:
                raise LabError("시간이 부족해 멈췄어요(52초).")
            resp = _claude(key, body, left)
            u = resp.get("usage") or {}
            usage["input"] += int(u.get("input_tokens") or 0)
            usage["output"] += int(u.get("output_tokens") or 0)
            content = resp.get("content") or []
            uses = [c for c in content if c.get("type") == "tool_use"]
            if resp.get("stop_reason") != "tool_use" or not uses:
                text = "\n".join(c.get("text", "") for c in content if c.get("type") == "text").strip()
                return {"ok": True, "text": text, "seconds": round(time.time() - t0, 1), "trace": trace,
                        "usage": usage, "model": model, "mcp": mcp_name}
            body["messages"].append({"role": "assistant", "content": content})
            results = []
            for u_ in uses:
                s = time.time()
                try:
                    out, is_err = client.call(u_["name"], u_.get("input") or {})
                except LabError as e:
                    out, is_err = str(e), True
                trace.append({"tool": u_["name"], "input": u_.get("input") or {}, "output": out[:2000],
                              "error": is_err, "ms": int((time.time() - s) * 1000)})
                results.append({"type": "tool_result", "tool_use_id": u_["id"], "content": out[:TOOL_TEXT_MAX] or "(빈 결과)",
                                "is_error": is_err})
            body["messages"].append({"role": "user", "content": results})
        raise LabError(f"도구를 {MAX_STEPS}번 넘게 불러서 멈췄어요.")
    except LabError as e:
        return {"ok": False, "error": str(e), "seconds": round(time.time() - t0, 1), "trace": trace, "usage": usage}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"처리 중 오류가 났어요 ({type(e).__name__}).", "seconds": round(time.time() - t0, 1),
                "trace": trace, "usage": usage}


# ---------------------------------------------------------------- 페이지

def lab_html() -> str:
    opts = "".join(f'<option value="{k}">{v[0]}</option>' for k, v in MCP_SERVERS.items())
    model = (os.environ.get("LAB_MODEL") or DEFAULT_MODEL).strip()
    return (LAB_HTML.replace("/*__MD_JS__*/", MD_JS).replace("__MCP_OPTIONS__", opts)
            .replace("__MODEL__", model))


LAB_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 지시문 시험장</title>
<style>
  * { box-sizing:border-box; }
  html, body { height:100%; margin:0; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; background:#f6f7fb; color:#1b1f2a;
         display:flex; flex-direction:column; font-size:15px; }
  header { background:#fff; border-bottom:1px solid #e4e7ef; padding:8px 12px; display:flex; flex-wrap:wrap; align-items:center; gap:8px; }
  header b { font-size:16px; } .muted { color:#8a90a2; font-size:12px; }
  header select, header button, .bar button { border:1px solid #d4d8e3; background:#fff; border-radius:8px; padding:5px 10px; font:inherit; font-size:13px; cursor:pointer; }
  header .sp { margin-left:auto; display:flex; gap:6px; flex-wrap:wrap; }
  #promptBox { background:#fff; border-bottom:1px solid #e4e7ef; padding:8px 12px; }
  #promptBox summary { cursor:pointer; font-size:13px; font-weight:700; }
  #prompt { width:100%; height:38vh; margin-top:6px; border:1px solid #d4d8e3; border-radius:8px; padding:8px; font:12.5px/1.5 ui-monospace,Menlo,Consolas,monospace; }
  #log { flex:1; overflow-y:auto; padding:14px; display:flex; flex-direction:column; gap:10px; max-width:820px; width:100%; margin:0 auto; }
  .m { max-width:88%; padding:10px 13px; border-radius:14px; word-break:break-word; line-height:1.55; }
  .me { align-self:flex-end; background:#3b5bfd; color:#fff; border-bottom-right-radius:4px; white-space:pre-wrap; }
  .ai { align-self:flex-start; background:#fff; border:1px solid #e4e7ef; border-bottom-left-radius:4px; display:flex; flex-direction:column; gap:6px; }
  .ai.raw { white-space:pre-wrap; display:block; font-family:inherit; }
  .ai > * { margin:0; } .ai p, .ai li { white-space:pre-wrap; overflow-wrap:anywhere; }
  .ai a { color:#1a6dff; text-decoration:underline; text-underline-offset:2px; }
  .ai ul, .ai ol { padding-left:22px; }
  .ai pre { background:#f3f4f7; border:1px solid #e4e7ef; border-radius:8px; padding:10px 12px; white-space:pre-wrap; font:13px/1.55 ui-monospace,Menlo,Consolas,monospace; }
  .ai code { font:13px ui-monospace,Menlo,Consolas,monospace; background:#f3f4f7; border-radius:4px; padding:0 3px; }
  .ai pre code { background:none; padding:0; }
  .ai blockquote { border-left:3px solid #d4d8e3; padding-left:10px; color:#4a5165; }
  .ai h1,.ai h2,.ai h3,.ai h4 { font-size:15px; }
  .meta { align-self:flex-start; font-size:11.5px; color:#8a90a2; margin-top:-6px; max-width:88%; }
  .meta details { margin-top:3px; } .meta summary { cursor:pointer; }
  .tool { background:#fbfbfd; border:1px solid #e4e7ef; border-radius:8px; padding:6px 8px; margin-top:4px; color:#3a4152;
          font:11.5px/1.45 ui-monospace,Menlo,Consolas,monospace; white-space:pre-wrap; overflow-wrap:anywhere; max-height:240px; overflow:auto; }
  .tool.bad { border-color:#f1b5b5; }
  .err { align-self:center; color:#c92a2a; font-size:13px; } .sys { align-self:center; color:#8a90a2; font-size:12.5px; }
  .cmp { align-self:stretch; background:#fff; border:1px solid #d4d8e3; border-radius:12px; padding:10px 12px; font-size:13px; }
  .cmp .ok { color:#2b8a3e; font-weight:700; } .cmp .no { color:#c92a2a; font-weight:700; }
  .cmp details { margin-top:6px; } .cmp summary { cursor:pointer; }
  .cmp .run { white-space:pre-wrap; background:#f8f9fc; border-radius:8px; padding:8px; margin-top:4px; font-size:13px; }
  form { background:#fff; border-top:1px solid #e4e7ef; padding:8px; }
  .row { display:flex; gap:6px; max-width:820px; margin:0 auto; }
  textarea#q { flex:1; resize:none; height:46px; max-height:160px; border:1px solid #d4d8e3; border-radius:10px; padding:11px 12px; font:inherit; }
  .btns { display:flex; flex-direction:column; gap:4px; }
  .btns button { border:0; background:#3b5bfd; color:#fff; border-radius:8px; padding:6px 12px; font:inherit; font-size:13px; font-weight:700; cursor:pointer; }
  .btns button.sub { background:#eef1ff; color:#3b5bfd; }
  .btns button:disabled { opacity:.5; cursor:default; }
</style>
</head>
<body>
<header>
  <b>집핏 지시문 시험장</b><span class="muted">__MODEL__ · 빌더 밖 · 기존 에이전트와 무관</span>
  <span class="sp">
    <select id="mcp" title="도구로 쓸 MCP 서버">__MCP_OPTIONS__</select>
    <select id="view" title="답 보기 방식"><option value="pg">Playground처럼</option><option value="raw">글자 그대로(카톡·API)</option></select>
    <button id="new" type="button">새 대화</button>
  </span>
</header>
<details id="promptBox"><summary>지시문 (이 브라우저에만 저장, 요청마다 같이 보냄) <span id="plen" class="muted"></span></summary>
  <textarea id="prompt" placeholder="빌더 에이전트 카드의 지시문을 그대로 붙여 넣으세요."></textarea>
</details>
<div id="log"></div>
<form id="f"><div class="row">
  <textarea id="q" placeholder="메시지 입력 (Enter 보내기, Shift+Enter 줄바꿈)"></textarea>
  <div class="btns"><button id="send">보내기</button><button id="x3" type="button" class="sub" title="같은 문장을 새 대화로 3번 보내 결과를 비교">새 대화로 3번</button></div>
</div></form>
<script>
/*__MD_JS__*/
const $ = id => document.getElementById(id);
const LS = k => { try { return localStorage.getItem(k) || ""; } catch (e) { return ""; } };
const LSset = (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} };
let hist = [], pass = LS("zipfit.lab.pass"), busy = false;
$("prompt").value = LS("zipfit.lab.prompt"); $("mcp").value = LS("zipfit.lab.mcp") || "dev"; $("view").value = LS("zipfit.lab.view") || "raw";
const plen = () => $("plen").textContent = $("prompt").value ? `· ${$("prompt").value.length.toLocaleString()}자` : "· 비어 있음";
plen(); if (!$("prompt").value) $("promptBox").open = true;
$("prompt").addEventListener("input", () => { LSset("zipfit.lab.prompt", $("prompt").value); plen(); });
$("mcp").onchange = () => LSset("zipfit.lab.mcp", $("mcp").value);
$("view").onchange = () => { LSset("zipfit.lab.view", $("view").value); document.querySelectorAll(".ai").forEach(paint); };
function scroll() { $("log").scrollTop = $("log").scrollHeight; }
function add(cls, text) { const d = document.createElement("div"); d.className = cls; d.textContent = text; $("log").appendChild(d); scroll(); return d; }
function paint(d) { const raw = $("view").value === "raw"; d.classList.toggle("raw", raw); if (raw) d.textContent = d.dataset.t; else d.innerHTML = md(d.dataset.t); }
function toolBox(t) { const b = document.createElement("div"); b.className = "tool" + (t.error ? " bad" : "");
  b.textContent = `${t.tool}  (${t.ms}ms${t.error ? ", 오류" : ""})\n입력: ${JSON.stringify(t.input)}\n결과: ${t.output}`; return b; }
function metaLine(d) { const m = document.createElement("div"); m.className = "meta";
  const tk = d.usage ? ` · 토큰 입력 ${d.usage.input.toLocaleString()} / 출력 ${d.usage.output.toLocaleString()}` : "";
  m.textContent = `${d.seconds ?? "?"}초 · 도구 ${(d.trace || []).length}번${tk}`;
  if ((d.trace || []).length) { const det = document.createElement("details"); const s = document.createElement("summary"); s.textContent = "도구 호출 보기";
    det.appendChild(s); d.trace.forEach(t => det.appendChild(toolBox(t))); m.appendChild(det); }
  return m; }
function addAnswer(d) { const a = document.createElement("div"); a.className = "m ai"; a.dataset.t = d.text || "(빈 답)"; paint(a); $("log").appendChild(a); $("log").appendChild(metaLine(d)); scroll(); }
async function call(message, history) {
  const body = JSON.stringify({ message, history, system: $("prompt").value, mcp: $("mcp").value });
  const go = () => fetch("/api/lab/chat", { method: "POST", headers: { "Content-Type": "application/json", "X-Pass": pass }, body });
  let r = await go();
  if (r.status === 401) { pass = prompt("시험장 비밀번호를 입력하세요") || ""; LSset("zipfit.lab.pass", pass); r = await go(); }
  return await r.json();
}
function ready() { if (!$("prompt").value.trim()) { $("promptBox").open = true; add("err", "지시문을 먼저 붙여 넣어 주세요."); return false; } return true; }
function lock(v) { busy = v; $("send").disabled = v; $("x3").disabled = v; }
add("sys", "새 대화예요. 빌더처럼 이전 턴은 글만 기억해요(도구 호출 기록은 넘기지 않음).");
$("new").onclick = () => { if (busy) return; hist = []; $("log").innerHTML = ""; add("sys", "새 대화를 시작했어요."); $("q").focus(); };
$("q").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("f").requestSubmit(); } });
function waiting() { const w = add("sys", "답을 기다리는 중…"); const t0 = Date.now();
  const iv = setInterval(() => w.textContent = `답을 기다리는 중… ${Math.round((Date.now() - t0) / 1000)}초`, 1000);
  return () => { clearInterval(iv); w.remove(); }; }
$("f").onsubmit = async e => {
  e.preventDefault(); const msg = $("q").value.trim(); if (!msg || busy || !ready()) return;
  lock(true); $("q").value = ""; add("m me", msg); const done = waiting();
  try { const d = await call(msg, hist); done();
    if (d.ok) { hist.push({ role: "user", text: msg }, { role: "assistant", text: d.text }); addAnswer(d); }
    else { add("err", d.error || "실패했어요."); if (d.trace && d.trace.length) $("log").appendChild(metaLine(d)); }
  } catch (err) { done(); add("err", "서버에 연결하지 못했어요."); }
  lock(false); $("q").focus();
};
const ids = t => (String(t).match(/L\d{3,4}/g) || []).join(",");
const norm = t => String(t).replace(/\s+/g, " ").trim();
$("x3").onclick = async () => {
  const msg = $("q").value.trim(); if (!msg || busy || !ready()) return;
  lock(true); add("m me", msg + "\n(새 대화로 3번)"); const done = waiting();
  const rs = await Promise.all([0, 1, 2].map(() => call(msg, []).catch(() => ({ ok: false, error: "연결 실패" }))));
  done();
  const box = document.createElement("div"); box.className = "cmp";
  const oks = rs.filter(r => r.ok);
  const sameIds = oks.length === 3 && new Set(oks.map(r => ids(r.text))).size === 1;
  const sameText = oks.length === 3 && new Set(oks.map(r => norm(r.text))).size === 1;
  const head = document.createElement("div");
  head.innerHTML = `3번 결과: 성공 ${oks.length}/3 · 매물 순서 <span class="${sameIds ? "ok" : "no"}">${sameIds ? "같음" : "다름"}</span> · 문장 <span class="${sameText ? "ok" : "no"}">${sameText ? "같음" : "다름"}</span>`;
  box.appendChild(head);
  rs.forEach((r, i) => { const det = document.createElement("details"); const s = document.createElement("summary");
    s.textContent = `${i + 1}번째 · ${r.ok ? `${r.seconds}초 · 도구 ${(r.trace || []).length}번 · 매물 ${ids(r.text) || "없음"}` : "실패: " + (r.error || "")}`;
    det.appendChild(s); const run = document.createElement("div"); run.className = "run"; run.textContent = r.ok ? r.text : (r.error || "");
    det.appendChild(run); (r.trace || []).forEach(t => det.appendChild(toolBox(t))); box.appendChild(det); });
  $("log").appendChild(box); scroll(); lock(false);
};
</script>
</body>
</html>
"""
