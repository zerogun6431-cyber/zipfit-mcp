"""빌더 운영 엔드포인트 시험용 채팅 페이지 (/chat).

- 화면은 채팅만. 답은 빌더 Playground '결과'와 같은 방식으로 보여 준다: 빈 줄마다 문단(줄바꿈 유지),
  **굵게**, [글](주소)·맨 주소는 새 탭 링크, ``` 코드 블록, - / 1. 목록. HTML은 모두 이스케이프(그대로 실행 안 함).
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

DEFAULT_AGENT_URL = "https://sierra-a89fa-fe7cd7.agent.be-myagent.ai/agent/v1/run"   # 우성 '집핏' 새 배포 (2026-12-10 검수 통과)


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


# 답 글 → HTML (Playground 결과와 같은 규칙). 테스트에서 node로 직접 돌려 본다.
MD_JS = r"""
function esc(s){return s.replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function trimUrl(u){let t="";while(/[.,!?;:'"]$/.test(u)||(u.endsWith(")")&&(u.split("(").length<u.split(")").length))){t=u.slice(-1)+t;u=u.slice(0,-1);}return [u,t];}
function inline(src){
  const keep=[];const put=h=>{keep.push(h);return "\u0000"+(keep.length-1)+"\u0000";};
  let s=src.replace(/`([^`\n]+)`/g,(m,c)=>put("<code>"+esc(c)+"</code>"));
  s=s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g,(m,t,u)=>put('<a href="'+esc(u)+'" target="_blank" rel="noopener noreferrer">'+bold(esc(t))+"</a>"));
  s=s.replace(/https?:\/\/[A-Za-z0-9\-._~:/?#@!$&'*+,;=%()]+/g,m=>{const [u,t]=trimUrl(m);return put('<a href="'+esc(u)+'" target="_blank" rel="noopener noreferrer">'+esc(u)+"</a>")+t;});
  s=bold(esc(s));
  return s.replace(/\u0000(\d+)\u0000/g,(m,i)=>keep[+i]);
}
function bold(s){
  s=s.replace(/\*\*(?=\S)([^\n]*?\S)\*\*/g,"<strong>$1</strong>");
  return s.replace(/(^|[^\w*])\*(?=\S)([^*\n]*?[^\s*])\*(?![\w*])/g,"$1<em>$2</em>");
}
const BUL=/^\s*[-*+]\s+/, NUM=/^\s*(\d+)[.)]\s+/, FENCE=/^\s*```/, HEAD=/^(#{1,6})\s+(.*)$/, QUOTE=/^\s*>\s?/, RULE=/^\s*([-*_])(\s*\1){2,}\s*$/;
function md(src){
  const L=String(src||"").replace(/\r\n?/g,"\n").split("\n");const out=[];let i=0;
  while(i<L.length){
    const l=L[i];
    if(!l.trim()){i++;continue;}
    if(FENCE.test(l)){const b=[];i++;while(i<L.length&&!FENCE.test(L[i]))b.push(L[i++]);i++;out.push("<pre><code>"+esc(b.join("\n"))+"</code></pre>");continue;}
    const h=l.match(HEAD);if(h){out.push("<h"+h[1].length+">"+inline(h[2])+"</h"+h[1].length+">");i++;continue;}
    if(RULE.test(l)){out.push("<hr>");i++;continue;}
    if(QUOTE.test(l)){const b=[];while(i<L.length&&QUOTE.test(L[i]))b.push(L[i++].replace(QUOTE,""));out.push("<blockquote>"+md(b.join("\n"))+"</blockquote>");continue;}
    const isB=BUL.test(l), n=l.match(NUM);
    if(isB||n){
      const re=isB?BUL:NUM, items=[];
      while(i<L.length){
        if(re.test(L[i])){items.push(L[i].replace(re,""));i++;}
        else if(L[i].trim()&&/^\s+/.test(L[i])&&items.length){items[items.length-1]+="\n"+L[i].trim();i++;}
        else break;
      }
      const li=items.map(x=>"<li>"+inline(x)+"</li>").join("");
      out.push(isB?"<ul>"+li+"</ul>":'<ol start="'+parseInt(n[1],10)+'">'+li+"</ol>");continue;
    }
    const b=[l];i++;
    while(i<L.length&&L[i].trim()&&!FENCE.test(L[i])&&!HEAD.test(L[i])&&!QUOTE.test(L[i])&&!BUL.test(L[i])&&!/^\s*1[.)]\s+/.test(L[i]))b.push(L[i++]);
    out.push("<p>"+inline(b.join("\n"))+"</p>");
  }
  return out.join("");
}
"""


def chat_html() -> str:
    host = agent_url().split("/")[2]
    return CHAT_HTML.replace("__HOST__", host).replace("/*__MD_JS__*/", MD_JS)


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
  header .btns { margin-left:auto; display:flex; gap:6px; align-items:center; }
  #who { width:90px; border:1px solid #d4d8e3; border-radius:8px; padding:6px 8px; font:inherit; font-size:13px; }
  #panel .tabs { display:flex; gap:6px; padding:4px 0 6px; }
  #panel .tabs button.on { background:#3b5bfd; color:#fff; border-color:#3b5bfd; }
  #panel .it b { font-weight:600; color:#3b5bfd; flex:none; }
  #panel { background:#fff; border-bottom:1px solid #e4e7ef; max-height:45vh; overflow-y:auto; padding:8px 16px; }
  #panel .it { display:flex; gap:8px; align-items:center; padding:7px 0; border-bottom:1px solid #f0f1f5; font-size:13px; }
  #panel .it span { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  #panel .it small { color:#8a90a2; }
  #panel .it.cur span { font-weight:700; }
  #panel button { border:1px solid #d4d8e3; background:#fff; border-radius:6px; padding:3px 8px; font:inherit; font-size:12px; cursor:pointer; }
  #panel .top { display:flex; gap:8px; align-items:center; padding:4px 0 8px; font-size:12.5px; color:#8a90a2; }
  #panel .top button { margin-left:auto; }
  header button { border:1px solid #d4d8e3; background:#fff; border-radius:8px; padding:6px 12px; font:inherit; font-size:13px; cursor:pointer; }
  #log { flex:1; overflow-y:auto; padding:16px; display:flex; flex-direction:column; gap:10px; max-width:760px; width:100%; margin:0 auto; }
  .m { max-width:85%; padding:10px 13px; border-radius:14px; word-break:break-word; line-height:1.55; }
  .me { align-self:flex-end; background:#3b5bfd; color:#fff; border-bottom-right-radius:4px; white-space:pre-wrap; }
  .ai { align-self:flex-start; background:#fff; border:1px solid #e4e7ef; border-bottom-left-radius:4px; display:flex; flex-direction:column; gap:6px; }
  .ai > * { margin:0; }
  .ai p, .ai li { white-space:pre-wrap; overflow-wrap:anywhere; }
  .ai a { color:#1a6dff; text-decoration:underline; text-underline-offset:2px; }
  .ai strong { font-weight:700; }
  .ai ul, .ai ol { padding-left:22px; }
  .ai pre { background:#f3f4f7; border:1px solid #e4e7ef; border-radius:8px; padding:10px 12px; white-space:pre-wrap; overflow-wrap:anywhere;
            font:13px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,"D2Coding",monospace; }
  .ai code { font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,"D2Coding",monospace; background:#f3f4f7; border-radius:4px; padding:0 3px; }
  .ai pre code { background:none; padding:0; }
  .ai blockquote { border-left:3px solid #d4d8e3; padding-left:10px; color:#4a5165; }
  .ai h1, .ai h2, .ai h3, .ai h4, .ai h5, .ai h6 { font-size:15px; font-weight:700; }
  .ai hr { border:0; border-top:1px solid #e4e7ef; width:100%; }
  .meta { align-self:flex-start; font-size:11.5px; color:#8a90a2; margin-top:-6px; display:flex; gap:8px; align-items:center; }
  .meta button { border:0; background:none; color:#8a90a2; font:inherit; cursor:pointer; padding:0; text-decoration:underline; }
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
<header><b>집핏</b><span class="host">__HOST__</span><span class="btns"><input id="who" placeholder="내 이름" maxlength="20"><button id="dl" type="button">내려받기</button><button id="hist" type="button">기록</button><button id="new" type="button">새 대화</button></span></header>
<div id="panel" hidden></div>
<div id="log"></div>
<form id="f"><div class="row"><textarea id="q" placeholder="메시지 입력 (Enter 보내기)"></textarea><button id="send">보내기</button></div></form>
<script>
/*__MD_JS__*/
const $ = id => document.getElementById(id);
const HOST = "__HOST__", KEY = "zipfit_chat_log_v1", MAXC = 100;
let sid = "", pass = "", busy = false, conv = null, viewOnly = false, tab = "mine", shared = null;
const WHO = "zipfit_chat_who";
try { $("who").value = localStorage.getItem(WHO) || ""; } catch (e) {}
$("who").addEventListener("change", () => { try { localStorage.setItem(WHO, $("who").value.trim()); } catch (e) {} });
function me() { return $("who").value.trim(); }
async function api(url, opt) {
  opt = opt || {}; const h = Object.assign({ "Content-Type": "application/json" }, opt.headers || {});
  let r = await fetch(url, Object.assign({}, opt, { headers: Object.assign({}, h, { "X-Pass": pass }) }));
  if (r.status === 401) { pass = prompt("비밀번호를 입력하세요") || ""; r = await fetch(url, Object.assign({}, opt, { headers: Object.assign({}, h, { "X-Pass": pass }) })); }
  return r.json();
}
function now() { return new Date().toISOString(); }
function hms(iso) { const t = new Date(iso); return [t.getHours(), t.getMinutes(), t.getSeconds()].map(x => String(x).padStart(2, "0")).join(":"); }
function stamp(iso) { const t = new Date(iso); return t.getFullYear() + "-" + String(t.getMonth() + 1).padStart(2, "0") + "-" + String(t.getDate()).padStart(2, "0") + " " + hms(iso); }
function loadAll() { try { return JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { return []; } }
function saveAll(a) { try { localStorage.setItem(KEY, JSON.stringify(a.slice(0, MAXC))); } catch (e) {} }
function persist() {
  if (!conv || !conv.turns.length) return;
  conv.author = me() || "이름 없음";
  const a = loadAll().filter(c => c.sid !== conv.sid); a.unshift(conv); saveAll(a);
  if (shared !== false) api("/api/chats", { method: "POST", body: JSON.stringify({ conv }) }).then(d => { shared = d.shared !== false; }).catch(() => {});
  if (!$("panel").hidden && tab === "mine") renderPanel();
}
function newSession() {
  sid = "web-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
  conv = { sid, host: HOST, started: now(), turns: [] }; viewOnly = false;
}
function add(cls, text) { const d = document.createElement("div"); d.className = cls; d.textContent = text; $("log").appendChild(d); $("log").scrollTop = $("log").scrollHeight; return d; }
function addAnswer(text, seconds, at) {
  const d = document.createElement("div"); d.className = "m ai"; d.innerHTML = md(text); $("log").appendChild(d);
  const m = document.createElement("div"); m.className = "meta";
  m.textContent = `${hms(at || now())} · ${seconds}초 소요`;
  const c = document.createElement("button"); c.type = "button"; c.textContent = "복사";
  c.onclick = async () => { try { await navigator.clipboard.writeText(text); c.textContent = "복사됨"; setTimeout(() => c.textContent = "복사", 1200); } catch (e) {} };
  m.appendChild(c); $("log").appendChild(m); $("log").scrollTop = $("log").scrollHeight;
}
function toText(c) {
  const L = ["집핏 엔드포인트 대화 기록", "엔드포인트: " + c.host, "세션: " + c.sid, "시작: " + stamp(c.started), "턴 수: " + c.turns.filter(t => t.role === "user").length, ""];
  for (const t of c.turns) {
    if (t.role === "user") L.push(`[${hms(t.at)}] 사용자:`, t.text, "");
    else if (t.role === "ai") L.push(`[${hms(t.at)}] 집핏 (${t.seconds}초):`, t.text, "");
    else L.push(`[${hms(t.at)}] 오류: ${t.text}`, "");
  }
  return L.join("\n");
}
function fileStamp(iso) { return stamp(iso).replace(/[-: ]/g, "").replace(/^(\d{8})(\d{4}).*/, "$1_$2"); }
function download(name, body, type) {
  const b = new Blob([body], { type }); const u = URL.createObjectURL(b);
  const a = document.createElement("a"); a.href = u; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 1000);
}
function dlConv(c) { download(`zipfit_chat_${fileStamp(c.started)}.txt`, "﻿" + toText(c), "text/plain;charset=utf-8"); }
function showConv(c, ro) {
  $("log").innerHTML = "";
  add("sys", ro ? `${c.author || "이름 없음"}님의 대화 · ${stamp(c.started)} · 보기 전용이에요. 보내면 새 대화로 시작해요.`
                : `저장된 대화 · ${stamp(c.started)} · 이어서 보내면 같은 세션으로 이어져요.`);
  for (const t of c.turns) {
    if (t.role === "user") add("m me", t.text);
    else if (t.role === "ai") addAnswer(t.text, t.seconds, t.at);
    else add("err", t.text);
  }
}
function tabs(p) {
  const t = document.createElement("div"); t.className = "tabs";
  for (const [k, label] of [["mine", "내 기록"], ["team", "팀 기록"]]) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = label; if (tab === k) b.className = "on";
    b.onclick = () => { tab = k; renderPanel(); }; t.appendChild(b);
  }
  p.appendChild(t);
}
function row(p, c, cur, onOpen, onDl, onRm, author) {
  const it = document.createElement("div"); it.className = "it" + (cur ? " cur" : "");
  if (author !== undefined) { const w = document.createElement("b"); w.textContent = author || "이름 없음"; it.appendChild(w); }
  const sp = document.createElement("span"); sp.textContent = (c.first || "").replace(/\s+/g, " ");
  const sm = document.createElement("small"); sm.textContent = `${stamp(c.started)} · ${c.n}턴`;
  const op = document.createElement("button"); op.type = "button"; op.textContent = "열기"; op.onclick = onOpen;
  const dl = document.createElement("button"); dl.type = "button"; dl.textContent = "받기"; dl.onclick = onDl;
  it.append(sp, sm, op, dl);
  if (onRm) { const rm = document.createElement("button"); rm.type = "button"; rm.textContent = "삭제"; rm.onclick = onRm; it.appendChild(rm); }
  p.appendChild(it);
}
function summary(c) { return { first: (c.turns.find(t => t.role === "user") || {}).text || "", n: c.turns.filter(t => t.role === "user").length, started: c.started }; }
async function renderPanel() {
  const p = $("panel"); p.innerHTML = ""; tabs(p);
  const top = document.createElement("div"); top.className = "top"; p.appendChild(top);
  if (tab === "mine") {
    const a = loadAll();
    top.textContent = a.length ? `내 대화 ${a.length}개 (이 브라우저에 저장, 최대 ${MAXC}개)` : "저장된 대화가 없어요.";
    if (a.length) {
      const all = document.createElement("button"); all.type = "button"; all.textContent = "모두 받기(.txt)";
      all.onclick = () => download(`zipfit_chat_all_${fileStamp(now())}.txt`, "﻿" + a.map(toText).join("\n\n==========\n\n"), "text/plain;charset=utf-8");
      const js = document.createElement("button"); js.type = "button"; js.textContent = "모두 받기(.json)";
      js.onclick = () => download(`zipfit_chat_all_${fileStamp(now())}.json`, JSON.stringify(a, null, 2), "application/json");
      top.append(all, js);
    }
    for (const c of a) row(p, Object.assign(summary(c)), conv && c.sid === conv.sid,
      () => { if (busy) return; conv = c; sid = c.sid; viewOnly = false; showConv(c); p.hidden = true; },
      () => dlConv(c),
      () => { if (!confirm("이 대화를 지울까요? (팀 기록에서도 지워져요)")) return; saveAll(loadAll().filter(x => x.sid !== c.sid)); api("/api/chats", { method: "POST", body: JSON.stringify({ delete: c.sid }) }).catch(() => {}); renderPanel(); });
    return;
  }
  top.textContent = "팀 기록을 불러오는 중…";
  let d; try { d = await api("/api/chats"); } catch (e) { d = { ok: false, error: "서버에 연결하지 못했어요." }; }
  if (tab !== "team" || p.hidden) return;
  if (!d.ok) { top.textContent = d.shared === false ? "공유 저장소가 아직 연결되지 않았어요. (Vercel에 Upstash Redis 연결 필요)" : (d.error || "불러오지 못했어요."); return; }
  top.textContent = d.items.length ? `팀 대화 ${d.items.length}개` : "팀 기록이 아직 없어요.";
  const full = async it => { const r = await api("/api/chats?sid=" + encodeURIComponent(it.sid)); return r.conv; };
  for (const it of d.items) row(p, it, conv && it.sid === conv.sid,
    async () => { if (busy) return; const c = await full(it); if (!c) return; if (c.sid === sid) { showConv(c); } else { showConv(c, true); viewOnly = true; } p.hidden = true; },
    async () => { const c = await full(it); if (c) dlConv(c); },
    me() && it.author === me() ? async () => { if (!confirm("이 대화를 팀 기록에서 지울까요?")) return; await api("/api/chats", { method: "POST", body: JSON.stringify({ delete: it.sid }) }); renderPanel(); } : null,
    it.author);
}
newSession(); add("sys", "새 대화를 시작했어요. 대화는 자동 저장되고 '기록'의 팀 기록에서 팀원 대화도 볼 수 있어요. 오른쪽 위에 이름을 적어 두세요.");
$("new").onclick = () => { if (busy) return; $("log").innerHTML = ""; newSession(); add("sys", "새 대화를 시작했어요."); $("q").focus(); };
$("dl").onclick = () => { if (!conv.turns.length) { add("sys", "아직 저장할 대화가 없어요."); return; } dlConv(conv); };
$("hist").onclick = () => { const p = $("panel"); p.hidden = !p.hidden; if (!p.hidden) renderPanel(); };
$("q").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("f").requestSubmit(); } });
$("f").onsubmit = async e => {
  e.preventDefault();
  const msg = $("q").value.trim(); if (!msg || busy) return;
  if (viewOnly) { $("log").innerHTML = ""; newSession(); add("sys", "새 대화를 시작했어요."); }
  busy = true; $("send").disabled = true; $("q").value = "";
  add("m me", msg); conv.turns.push({ role: "user", text: msg, at: now() }); persist();
  const wait = add("sys", "답을 기다리는 중…"); const t0 = Date.now();
  const tick = setInterval(() => wait.textContent = `답을 기다리는 중… ${Math.round((Date.now() - t0) / 1000)}초`, 1000);
  try {
    const d = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: msg, session_id: sid }) });
    wait.remove();
    const at = now();
    if (d.ok) { addAnswer(d.text, d.seconds, at); conv.turns.push({ role: "ai", text: d.text, seconds: d.seconds, at }); }
    else { add("err", d.error || "실패했어요."); conv.turns.push({ role: "err", text: d.error || "실패했어요.", at }); }
  } catch (err) { wait.remove(); add("err", "서버에 연결하지 못했어요."); conv.turns.push({ role: "err", text: "서버에 연결하지 못했어요.", at: now() }); }
  persist();
  clearInterval(tick); busy = false; $("send").disabled = false; $("q").focus();
};
</script>
</body>
</html>
"""
