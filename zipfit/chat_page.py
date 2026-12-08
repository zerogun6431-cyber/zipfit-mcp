"""빌더 운영 엔드포인트 시험용 채팅 페이지 (/chat).

- 화면은 채팅만. 에이전트 답은 엔드포인트가 준 글을 그대로(마크다운 해석 없이) 보여 준다 — 심사위원이 보는 것과 같게.
- 브라우저는 /api/chat 만 부르고, 서버가 빌더 엔드포인트를 대신 부른다. API 키는 Vercel 환경 변수 BMA_API_KEY(또는 BMATEST_API_KEY)에만 둔다.
- 대화마다 세션 ID를 새로 만들어 X-Session-Id 로 보낸다(같은 대화는 기억, '새 대화'는 처음부터).
- CHAT_PASSCODE 를 넣어 두면 그 비밀번호를 아는 사람만 쓸 수 있다(토큰·사용료 보호).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

DEFAULT_AGENT_URL = "https://sierra-a89fa-68a711.agent.be-myagent.ai/agent/v1/run"   # 우성 '집핏' 0.5.0 (운영 중)


def agent_url() -> str:
    url = (os.environ.get("BMA_AGENT_URL") or DEFAULT_AGENT_URL).strip().rstrip("/")
    return url if url.endswith("/agent/v1/run") else url + "/agent/v1/run"


def _text(d) -> str | None:
    try:
        return d["outputs"][0]["outputs"][0]["results"]["message"]["text"]
    except Exception:  # noqa: BLE001
        return None


def call_agent(message: str, session_id: str) -> dict:
    key = (os.environ.get("BMA_API_KEY") or os.environ.get("BMATEST_API_KEY") or "").strip()
    if not key:
        return {"ok": False, "error": "서버에 BMA_API_KEY 가 없어요. Vercel 환경 변수에 넣고 다시 배포해 주세요."}
    body = json.dumps({"input_value": message, "input_type": "chat", "output_type": "chat",
                       "session_id": session_id}).encode()
    req = urllib.request.Request(agent_url(), data=body, method="POST", headers={
        "Content-Type": "application/json", "x-api-key": key, "X-Session-Id": session_id})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=55) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"엔드포인트가 HTTP {e.code}로 답했어요.", "seconds": round(time.time() - t, 1)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"엔드포인트를 부르지 못했어요 ({type(e).__name__}).", "seconds": round(time.time() - t, 1)}
    text = _text(d)
    if text is None:
        return {"ok": False, "error": "응답에서 답 글을 찾지 못했어요.", "seconds": round(time.time() - t, 1)}
    return {"ok": True, "text": text, "seconds": round(time.time() - t, 1)}


def chat_html() -> str:
    host = agent_url().split("/")[2]
    return CHAT_HTML.replace("__HOST__", host)


CHAT_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 엔드포인트 채팅</title>
<style>
  * { box-sizing:border-box; }
  html, body { height:100%; margin:0; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; background:#f6f7fb; color:#1b1f2a;
         display:flex; flex-direction:column; font-size:15px; }
  header { background:#fff; border-bottom:1px solid #e4e7ef; padding:10px 16px; display:flex; align-items:center; gap:10px; }
  header b { font-size:16px; } header .host { color:#8a90a2; font-size:12px; }
  header button { margin-left:auto; border:1px solid #d4d8e3; background:#fff; border-radius:8px; padding:6px 12px; font:inherit; font-size:13px; cursor:pointer; }
  #log { flex:1; overflow-y:auto; padding:16px; display:flex; flex-direction:column; gap:10px; max-width:760px; width:100%; margin:0 auto; }
  .m { max-width:85%; padding:10px 13px; border-radius:14px; white-space:pre-wrap; word-break:break-word; line-height:1.55; }
  .me { align-self:flex-end; background:#3b5bfd; color:#fff; border-bottom-right-radius:4px; }
  .ai { align-self:flex-start; background:#fff; border:1px solid #e4e7ef; border-bottom-left-radius:4px; }
  .meta { align-self:flex-start; font-size:11.5px; color:#8a90a2; margin-top:-6px; }
  .err { align-self:center; color:#c92a2a; font-size:13px; }
  .sys { align-self:center; color:#8a90a2; font-size:12.5px; }
  form { background:#fff; border-top:1px solid #e4e7ef; padding:10px; }
  .row { display:flex; gap:8px; max-width:760px; margin:0 auto; }
  textarea { flex:1; resize:none; height:46px; max-height:160px; border:1px solid #d4d8e3; border-radius:10px; padding:11px 12px; font:inherit; }
  form button { border:0; background:#3b5bfd; color:#fff; border-radius:10px; padding:0 18px; font:inherit; font-weight:700; cursor:pointer; }
  form button:disabled { opacity:.5; cursor:default; }
</style>
</head>
<body>
<header><b>집핏</b><span class="host">__HOST__</span><button id="new" type="button">새 대화</button></header>
<div id="log"></div>
<form id="f"><div class="row"><textarea id="q" placeholder="메시지 입력 (Enter 보내기)"></textarea><button id="send">보내기</button></div></form>
<script>
const $ = id => document.getElementById(id);
let sid = "", pass = "", busy = false;
function newSession() { sid = "web-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8); }
function add(cls, text) { const d = document.createElement("div"); d.className = cls; d.textContent = text; $("log").appendChild(d); $("log").scrollTop = $("log").scrollHeight; return d; }
newSession(); add("sys", "새 대화를 시작했어요. 답은 엔드포인트가 보낸 글 그대로예요.");
$("new").onclick = () => { if (busy) return; $("log").innerHTML = ""; newSession(); add("sys", "새 대화를 시작했어요."); $("q").focus(); };
$("q").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("f").requestSubmit(); } });
$("f").onsubmit = async e => {
  e.preventDefault();
  const msg = $("q").value.trim(); if (!msg || busy) return;
  busy = true; $("send").disabled = true; $("q").value = "";
  add("m me", msg);
  const wait = add("sys", "답을 기다리는 중…"); const t0 = Date.now();
  const tick = setInterval(() => wait.textContent = `답을 기다리는 중… ${Math.round((Date.now() - t0) / 1000)}초`, 1000);
  try {
    let r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json", "X-Pass": pass }, body: JSON.stringify({ message: msg, session_id: sid }) });
    if (r.status === 401) {
      pass = prompt("비밀번호를 입력하세요") || "";
      r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json", "X-Pass": pass }, body: JSON.stringify({ message: msg, session_id: sid }) });
    }
    const d = await r.json();
    wait.remove();
    if (d.ok) { add("m ai", d.text); add("meta", `${d.seconds}초`); }
    else add("err", d.error || "실패했어요.");
  } catch (err) { wait.remove(); add("err", "서버에 연결하지 못했어요."); }
  clearInterval(tick); busy = false; $("send").disabled = false; $("q").focus();
};
</script>
</body>
</html>
"""
