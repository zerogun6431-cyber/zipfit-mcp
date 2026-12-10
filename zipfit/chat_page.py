"""빌더 운영 엔드포인트 시험용 채팅 페이지 (/chat).

- 화면은 채팅만. 답은 빌더 Playground '결과'와 같은 방식으로 보여 준다: 빈 줄마다 문단(줄바꿈 유지),
  **굵게**, [글](주소)·맨 주소는 새 탭 링크, ``` 코드 블록, - / 1. 목록. HTML은 모두 이스케이프(그대로 실행 안 함).
- 브라우저는 /api/chat 만 부르고, 서버가 빌더 엔드포인트를 대신 부른다. API 키는 Vercel 환경 변수 BMA_API_KEY(또는 BMATEST_API_KEY)에만 둔다.
- 대화마다 세션 ID를 새로 만들어 X-Session-Id 로 보낸다(같은 대화는 기억, '새 대화'는 처음부터).
- CHAT_PASSCODE 를 넣어 두면 그 비밀번호를 아는 사람만 쓸 수 있다(토큰·사용료 보호).
- 에이전트 응답에 들어 있는 MCP 도구 호출 기록(tool_use: 이름·입력값·결과)도 뽑아 답 아래에 보여 준다.
  빌더 모니터링에는 실행 상세가 없어 도구 호출을 볼 수 없지만, 운영 엔드포인트 응답에는 들어 있다.
- 로그인 없이 별명만으로 사용자를 구분한다. 기록은 사용자별로 이 브라우저에만 저장되고,
  내보내기/가져오기(.json)로 다른 기기로 옮긴다. 사용자 분리는 보안이 아니다.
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


MAX_TOOL_OUTPUT = 2000
MAX_TOOL_INPUT = 2000


def _tool_calls(d) -> list:
    """운영 엔드포인트 응답에서 MCP 도구 호출 기록만 뽑는다.

    구조(2026-12-10 직접 호출 확인): results.message.data.content_blocks[*].contents 중
    type == "tool_use" 인 항목. 이름·입력값·결과 글·오류를 남긴다. 없으면 [].
    """
    try:
        msg = d["outputs"][0]["outputs"][0]["results"]["message"]
        blocks = (msg.get("data") or {}).get("content_blocks") or msg.get("content_blocks") or []
    except Exception:  # noqa: BLE001
        return []
    tools = []
    for b in blocks:
        for c in (b or {}).get("contents") or []:
            if (c or {}).get("type") != "tool_use":
                continue
            name = str(c.get("name") or "")[:80]
            if not name:
                continue
            try:
                inp = json.dumps(c.get("tool_input") or {}, ensure_ascii=False)[:MAX_TOOL_INPUT]
            except Exception:  # noqa: BLE001
                inp = ""
            out_text = ""
            try:
                out_text = str(((c.get("output") or {}).get("content") or [{}])[0].get("text", ""))[:MAX_TOOL_OUTPUT]
            except Exception:  # noqa: BLE001
                out_text = ""
            err = c.get("error")
            tools.append({"name": name, "input": inp, "output": out_text,
                          "error": (str(err)[:200] if err else None)})
            if len(tools) >= 10:
                return tools
    return tools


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
    return {"ok": True, "text": text, "seconds": round(time.time() - t, 1), "tools": _tool_calls(d)}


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
  body { font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; background:#f7f8fa; color:#171a21;
         display:flex; flex-direction:column; font-size:15px; line-height:1.55; }
  header { background:#fff; border-bottom:1px solid #e8eaef; padding:12px 20px; display:flex; align-items:center; gap:12px; }
  header .brand { display:flex; align-items:baseline; gap:8px; min-width:0; }
  header b { font-size:17px; letter-spacing:-.01em; white-space:nowrap; }
  header .host { color:#9aa0b0; font-size:12px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  header .btns { margin-left:auto; display:flex; gap:2px; }
  header button { border:1px solid transparent; background:transparent; color:#4a5165; border-radius:999px; padding:7px 12px; font:inherit; font-size:13px; cursor:pointer; white-space:nowrap; }
  header button:hover { background:#f0f2f6; }
  header button#new { background:#3b5bfd; color:#fff; font-weight:700; margin-left:4px; }
  header button#new:hover { background:#2f4fe0; }
  header .who { font-size:12.5px; font-weight:600; color:#3f4657; background:#eef1f6; border-radius:999px; padding:6px 11px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:180px; }
  #panel { background:#fff; border-bottom:1px solid #e8eaef; max-height:50vh; overflow-y:auto; padding:12px 20px 14px; }
  #panel .it { display:flex; gap:10px; align-items:center; padding:9px 10px; border-radius:10px; font-size:13.5px; }
  #panel .it:hover { background:#f7f8fa; }
  #panel .it span { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  #panel .it small { color:#9aa0b0; white-space:nowrap; }
  #panel .it.cur { background:#eef3ff; }
  #panel .it.cur span { font-weight:700; }
  #panel button { border:1px solid #e2e5ec; background:#fff; color:#4a5165; border-radius:999px; padding:4px 10px; font:inherit; font-size:12px; cursor:pointer; white-space:nowrap; }
  #panel button:hover { border-color:#c9cedb; }
  #panel .top { display:flex; gap:8px; align-items:center; padding:6px 2px 10px; font-size:12.5px; font-weight:600; color:#6b7280; }
  #panel .top button { margin-left:auto; font-weight:400; }
  #panel .prof { border-bottom:1px solid #eef0f4; padding-bottom:10px; margin-bottom:8px; }
  #panel .share { border:1px solid #e8eaef; background:#fbfbfc; border-radius:12px; padding:10px 12px; margin-bottom:10px; }
  #panel .share .top { padding:0 0 4px; }
  #panel .share .note { padding:0 0 8px; }
  #panel .share .top button { margin-left:0; }
  #panel .tabs { display:flex; gap:6px; padding:2px 0 10px; }
  #panel .tabs button.on { background:#3b5bfd; color:#fff; border-color:#3b5bfd; }
  #panel .it b { font-weight:600; color:#3b5bfd; flex:none; }
  #panel .prof .it.cur span { font-weight:700; }
  #panel .note { font-size:12px; color:#9aa0b0; padding:2px 2px 8px; }
  #log { flex:1; overflow-y:auto; padding:24px 20px 16px; display:flex; flex-direction:column; gap:12px; max-width:760px; width:100%; margin:0 auto; }
  .m { max-width:82%; padding:12px 15px; border-radius:16px; word-break:break-word; line-height:1.6; }
  .me { align-self:flex-end; background:#3b5bfd; color:#fff; border-bottom-right-radius:5px; white-space:pre-wrap; }
  .ai { align-self:flex-start; background:#fff; border:1px solid #e8eaef; border-bottom-left-radius:5px; box-shadow:0 1px 2px rgba(16,24,40,.04); display:flex; flex-direction:column; gap:6px; }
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
  .meta { align-self:flex-start; font-size:11.5px; color:#9aa0b0; margin-top:-8px; display:flex; gap:8px; align-items:center; }
  .meta button { border:0; background:none; color:#9aa0b0; font:inherit; cursor:pointer; padding:0; text-decoration:underline; }
  .tools { border-top:1px solid #eef0f4; padding-top:6px; font-size:12.5px; color:#4a5165; }
  .tools summary { cursor:pointer; color:#3b5bfd; font-weight:600; }
  .tools .tname { font-weight:700; color:#171a21; margin-top:8px; }
  .tools pre { background:#f3f4f7; border:1px solid #e4e7ef; border-radius:8px; padding:8px 10px; white-space:pre-wrap; overflow-wrap:anywhere;
               font:12px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,"D2Coding",monospace; margin:4px 0 0; }
  .err { align-self:center; color:#c92a2a; font-size:13px; }
  .sys { align-self:center; color:#6b7280; font-size:12.5px; background:#eef1f6; border-radius:999px; padding:4px 12px; }
  form { background:#fff; border-top:1px solid #e8eaef; padding:12px 16px 14px; }
  .row { display:flex; gap:8px; max-width:760px; margin:0 auto; }
  textarea { flex:1; resize:none; height:48px; max-height:160px; border:1px solid #dfe3ea; border-radius:14px; padding:12px 14px; font:inherit; background:#fbfbfc; }
  textarea:focus { outline:none; border-color:#3b5bfd; background:#fff; box-shadow:0 0 0 3px rgba(59,91,253,.12); }
  form button { border:0; background:#3b5bfd; color:#fff; border-radius:14px; padding:0 20px; font:inherit; font-weight:700; cursor:pointer; }
  form button:hover { background:#2f4fe0; }
  form button:disabled { opacity:.5; cursor:default; }
  @media (max-width:640px) {
    header { padding:10px 12px; gap:8px; }
    header .host { display:none; }
    header .who { max-width:110px; }
    header button { padding:7px 9px; }
    #panel { padding:10px 12px 12px; }
    #log { padding:16px 12px; }
    .m { max-width:88%; }
  }
</style>

</head>
<body>
<header><div class="brand"><b>집핏</b><span class="host" title="운영 엔드포인트">__HOST__</span></div><span class="who" id="who"></span><span class="btns"><button id="prof" type="button">사용자</button><button id="dl" type="button">내려받기</button><button id="hist" type="button">기록</button><button id="new" type="button">새 대화</button></span></header>
<div id="panel" hidden></div>
<div id="log"></div>
<input id="imp" type="file" accept=".json,application/json" hidden>
<form id="f"><div class="row"><textarea id="q" placeholder="메시지 입력 (Enter 보내기)"></textarea><button id="send">보내기</button></div></form>
<script>
/*__MD_JS__*/
const $ = id => document.getElementById(id);
const HOST = "__HOST__", LEGACY_KEY = "zipfit_chat_log_v1", PROFILES_KEY = "zipfit_chat_profiles_v1", CURRENT_KEY = "zipfit_chat_current_profile_v1", MAXC = 100;
let profiles = [], currentProfile = null;
function newProfileId() { return "p-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8); }
function keyFor(id) { return LEGACY_KEY + "_" + id; }
function loadProfiles() { try { const a = JSON.parse(localStorage.getItem(PROFILES_KEY) || "[]"); return Array.isArray(a) ? a.filter(p => p && p.id && p.name) : []; } catch (e) { return []; } }
function saveProfiles() { try { localStorage.setItem(PROFILES_KEY, JSON.stringify(profiles)); } catch (e) {} }
function loadAllFor(id) { try { const a = JSON.parse(localStorage.getItem(keyFor(id)) || "[]"); return Array.isArray(a) ? a : []; } catch (e) { return []; } }
function renderWho() { if (currentProfile) $("who").textContent = "사용자: " + currentProfile.name; }
function ensureProfiles() {
  profiles = loadProfiles();
  if (!profiles.length) {
    let legacy = [];
    try { const a = JSON.parse(localStorage.getItem(LEGACY_KEY) || "[]"); if (Array.isArray(a)) legacy = a; } catch (e) {}
    const name = (prompt("집핏에서 사용할 별명을 입력하세요.\n로그인 없이, 이 브라우저에서만 사람을 구분해요.") || "").trim() || "사용자 1";
    const p = { id: newProfileId(), name, created: now() };
    profiles = [p]; saveProfiles();
    if (legacy.length) { try { localStorage.setItem(keyFor(p.id), JSON.stringify(legacy.slice(0, MAXC))); localStorage.removeItem(LEGACY_KEY); } catch (e) {} }
    currentProfile = p;
  } else {
    const cur = localStorage.getItem(CURRENT_KEY);
    currentProfile = profiles.find(p => p.id === cur) || profiles[0];
  }
  try { localStorage.setItem(CURRENT_KEY, currentProfile.id); } catch (e) {}
  renderWho();
}
function setCurrentProfile(id) {
  const p = profiles.find(x => x.id === id); if (!p || (currentProfile && p.id === currentProfile.id)) return;
  endSession();
  currentProfile = p; try { localStorage.setItem(CURRENT_KEY, p.id); } catch (e) {}
  renderWho(); $("log").innerHTML = ""; newSession();
  add("sys", `사용자를 '${p.name}'(으)로 바꿨어요. 이 사용자의 대화만 보여요.`);
  if (!$("panel").hidden) renderPanel();
}
function createProfile() {
  const name = (prompt("새 사용자의 별명을 입력하세요.") || "").trim(); if (!name) return;
  const p = { id: newProfileId(), name, created: now() };
  profiles.push(p); saveProfiles(); setCurrentProfile(p.id);
}
function renameProfile(id) {
  const p = profiles.find(x => x.id === id); if (!p) return;
  const name = (prompt("이 사용자의 새 별명을 입력하세요.", p.name) || "").trim(); if (!name || name === p.name) return;
  p.name = name; saveProfiles(); renderWho(); if (!$("panel").hidden) renderPanel();
}
function deleteProfile(id) {
  const p = profiles.find(x => x.id === id); if (!p) return;
  if (!confirm(`'${p.name}' 사용자를 지울까요?\n이 사용자의 대화 기록만 지워져요. 다른 사용자의 기록은 그대로예요.`)) return;
  try { localStorage.removeItem(keyFor(id)); } catch (e) {}
  profiles = profiles.filter(x => x.id !== id); saveProfiles();
  if (!profiles.length) { const d = { id: newProfileId(), name: "사용자 1", created: now() }; profiles = [d]; saveProfiles(); }
  if (currentProfile && currentProfile.id === id) { currentProfile = profiles[0]; try { localStorage.setItem(CURRENT_KEY, currentProfile.id); } catch (e) {} }
  renderWho(); $("log").innerHTML = ""; newSession(); add("sys", `'${p.name}' 사용자를 지웠어요.`);
  if (!$("panel").hidden) renderPanel();
}
function shareList() {
  const data = { app: "zipfit-chat", version: 1, sharedBy: currentProfile ? currentProfile.name : "", exportedAt: now(), conversations: loadAll() };
  download(`zipfit_chat_list_${fileStamp(now())}.json`, JSON.stringify(data, null, 2), "application/json");
}
function handleImportFile(file) {
  if (!file) return;
  const rd = new FileReader();
  rd.onload = () => {
    try {
      const d = JSON.parse(rd.result);
      const incoming = Array.isArray(d) ? d : (d && Array.isArray(d.conversations) ? d.conversations : null);
      if (!incoming) throw new Error("bad format");
      const incomingName = (d && d.profile && d.profile.name) || "알 수 없음";
      if (d && d.profile && d.profile.id && d.profile.id !== currentProfile.id) {
        if (!confirm(`가져올 파일은 '${incomingName}' 사용자의 기록이에요.\n현재 사용자 '${currentProfile.name}'에게 합칠까요? 다른 사용자의 기록은 건드리지 않아요.`)) return;
      }
      const valid = incoming.filter(c => c && typeof c.sid === "string" && Array.isArray(c.turns));
      const have = new Set(loadAll().map(c => c.sid));
      const added = valid.filter(c => !have.has(c.sid));
      const skipped = valid.length - added.length;
      if (added.length) saveAll([...added, ...loadAll()]);
      renderPanel();
      add("sys", `가져오기 완료: ${added.length}개 추가, ${skipped}개는 이미 있어서 건너뛰었어요.`);
    } catch (e) { add("sys", "가져올 수 없는 파일이에요. 이 페이지에서 내보낸 .json 파일을 골라주세요."); }
  };
  rd.readAsText(file);
}
let sid = "", pass = "", busy = false, conv = null, viewOnly = false, tab = "mine", shared = null;
async function api(url, opt) {
  opt = opt || {}; const h = Object.assign({ "Content-Type": "application/json" }, opt.headers || {});
  let r = await fetch(url, Object.assign({}, opt, { headers: Object.assign({}, h, { "X-Pass": pass }) }));
  if (r.status === 401) { pass = prompt("비밀번호를 입력하세요") || ""; r = await fetch(url, Object.assign({}, opt, { headers: Object.assign({}, h, { "X-Pass": pass }) })); }
  return r.json();
}
function now() { return new Date().toISOString(); }
function hms(iso) { const t = new Date(iso); return [t.getHours(), t.getMinutes(), t.getSeconds()].map(x => String(x).padStart(2, "0")).join(":"); }
function stamp(iso) { const t = new Date(iso); return t.getFullYear() + "-" + String(t.getMonth() + 1).padStart(2, "0") + "-" + String(t.getDate()).padStart(2, "0") + " " + hms(iso); }
function loadAll() { if (!currentProfile) return []; return loadAllFor(currentProfile.id); }
function saveAll(a) { if (!currentProfile) return; try { localStorage.setItem(keyFor(currentProfile.id), JSON.stringify(a.slice(0, MAXC))); } catch (e) {} }
function convTitle(c) {
  const n = (c.name || "").trim(); if (n) return n;
  const f = ((c.turns.find(t => t.role === "user") || {}).text || "").replace(/\s+/g, " ").trim();
  return f || "이름 없는 대화";
}
function renameConv(sid) {
  const a = loadAll(); const c = a.find(x => x.sid === sid); if (!c) return;
  const v = prompt("이 대화의 새 이름을 입력하세요.\n비우면 첫 메시지로 다시 표시돼요.", (c.name || "").trim() || convTitle(c));
  if (v === null) return;
  const name = v.trim().slice(0, 50);
  if (name) c.name = name; else delete c.name;
  saveAll(a);
  if (conv && conv.sid === sid) { if (name) conv.name = name; else delete conv.name; }
  renderPanel();
}
function persist() {
  if (!conv || !conv.turns.length) return;
  conv.author = currentProfile ? currentProfile.name : "이름 없음";
  const a = loadAll().filter(c => c.sid !== conv.sid); a.unshift(conv); saveAll(a);
  if (shared !== false) api("/api/chats", { method: "POST", body: JSON.stringify({ conv }) }).then(d => { shared = d.shared !== false; }).catch(() => {});
  if (!$("panel").hidden && tab === "mine") renderPanel();
}
function newSession() {
  sid = "web-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
  conv = { sid, host: HOST, started: now(), turns: [] }; viewOnly = false;
}
function endSession() {
  if (!conv || !conv.turns.length) return "";
  const title = convTitle(conv); persist(); return title;
}
function add(cls, text) { const d = document.createElement("div"); d.className = cls; d.textContent = text; $("log").appendChild(d); $("log").scrollTop = $("log").scrollHeight; return d; }
function addAnswer(text, seconds, at, tools) {
  const d = document.createElement("div"); d.className = "m ai"; d.innerHTML = md(text);
  if (Array.isArray(tools) && tools.length) {
    const det = document.createElement("details"); det.className = "tools";
    const sum = document.createElement("summary");
    sum.textContent = "도구 호출 " + tools.length + "개: " + tools.map(t => t.name).join(", ");
    det.appendChild(sum);
    for (const t of tools) {
      const nm = document.createElement("div"); nm.className = "tname"; nm.textContent = t.name || "도구"; det.appendChild(nm);
      if (t.input) { const pre = document.createElement("pre"); pre.textContent = "입력: " + t.input; det.appendChild(pre); }
      if (t.output) { const pre = document.createElement("pre"); pre.textContent = "결과: " + t.output; det.appendChild(pre); }
      if (t.error) { const pre = document.createElement("pre"); pre.textContent = "오류: " + t.error; det.appendChild(pre); }
    }
    d.appendChild(det);
  }
  $("log").appendChild(d);
  const m = document.createElement("div"); m.className = "meta";
  m.textContent = `${hms(at || now())} · ${seconds}초 소요`;
  const c = document.createElement("button"); c.type = "button"; c.textContent = "복사";
  c.onclick = async () => { try { await navigator.clipboard.writeText(text); c.textContent = "복사됨"; setTimeout(() => c.textContent = "복사", 1200); } catch (e) {} };
  m.appendChild(c); $("log").appendChild(m); $("log").scrollTop = $("log").scrollHeight;
}
function toText(c) {
  const L = ["집핏 엔드포인트 대화 기록", "엔드포인트: " + c.host, "세션: " + c.sid, "시작: " + stamp(c.started), "턴 수: " + c.turns.filter(t => t.role === "user").length, ""];
  if ((c.name || "").trim()) L.splice(3, 0, "이름: " + c.name.trim());
  if (c.author) L.splice(3, 0, "작성자: " + String(c.author).slice(0, 20));
  for (const t of c.turns) {
    if (t.role === "user") L.push(`[${hms(t.at)}] 사용자:`, t.text, "");
    else if (t.role === "ai") {
      L.push(`[${hms(t.at)}] 집핏 (${t.seconds}초):`, t.text, "");
      for (const tc of (t.tools || [])) {
        L.push(`  [도구] ${tc.name}: ${tc.input || ""}`);
        if (tc.output) L.push(`  결과: ${tc.output}`);
        if (tc.error) L.push(`  오류: ${tc.error}`);
      }
      if ((t.tools || []).length) L.push("");
    }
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
  add("sys", ro ? `${c.author || "이름 없음"}님의 대화 · ${convTitle(c)} · ${stamp(c.started)} · 보기 전용이에요. 보내면 새 대화로 시작해요.`
                : `저장된 대화 · ${convTitle(c)} · ${stamp(c.started)} · 이어서 보내면 같은 세션으로 이어져요.`);
  for (const t of c.turns) {
    if (t.role === "user") add("m me", t.text);
    else if (t.role === "ai") addAnswer(t.text, t.seconds, t.at, t.tools);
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
async function renderPanel() {
  const a = loadAll(); const p = $("panel"); p.innerHTML = "";
  const prof = document.createElement("div"); prof.className = "prof";
  const ph = document.createElement("div"); ph.className = "top"; ph.textContent = `현재 사용자: ${currentProfile.name} · 사용자 ${profiles.length}명`;
  prof.appendChild(ph);
  const note = document.createElement("div"); note.className = "note"; note.textContent = "로그인 없이, 이 브라우저에서 별명만으로 구분해요. 팀 기록 탭에서는 다른 브라우저의 대화도 볼 수 있어요.";
  prof.appendChild(note);
  for (const pr of profiles) {
    const it = document.createElement("div"); it.className = "it" + (pr.id === currentProfile.id ? " cur" : "");
    const sp = document.createElement("span"); sp.textContent = pr.name;
    const sm = document.createElement("small"); sm.textContent = `${loadAllFor(pr.id).length}개 대화`;
    const sw = document.createElement("button"); sw.type = "button"; sw.textContent = pr.id === currentProfile.id ? "사용 중" : "전환";
    sw.onclick = () => { if (busy) return; setCurrentProfile(pr.id); };
    const rn = document.createElement("button"); rn.type = "button"; rn.textContent = "이름 바꾸기"; rn.onclick = () => renameProfile(pr.id);
    const del = document.createElement("button"); del.type = "button"; del.textContent = "삭제"; del.onclick = () => deleteProfile(pr.id);
    it.append(sp, sm, sw, rn, del); prof.appendChild(it);
  }
  const mk = document.createElement("button"); mk.type = "button"; mk.textContent = "새 사용자 만들기"; mk.onclick = () => createProfile();
  prof.appendChild(mk); p.appendChild(prof);
  const share = document.createElement("div"); share.className = "share";
  const sh = document.createElement("div"); sh.className = "top"; sh.textContent = "목록 공유";
  share.appendChild(sh);
  const sn = document.createElement("div"); sn.className = "note";
  sn.textContent = "전체 목록 파일을 다른 사람에게 보내면, 그 사람도 이 페이지 기록에서 '가져오기'를 눌러 자기 브라우저에 저장할 수 있어요. 로그인 없이 파일로만 공유돼요.";
  share.appendChild(sn);
  const srow = document.createElement("div"); srow.className = "top";
  const sj = document.createElement("button"); sj.type = "button"; sj.textContent = "전체 목록 받기(.json)"; sj.onclick = () => shareList();
  const st = document.createElement("button"); st.type = "button"; st.textContent = "전체 목록 받기(.txt)";
  st.onclick = () => download(`zipfit_chat_all_${fileStamp(now())}.txt`, "﻿" + a.map(toText).join("\n\n==========\n\n"), "text/plain;charset=utf-8");
  const im = document.createElement("button"); im.type = "button"; im.textContent = "가져오기(.json)"; im.onclick = () => $("imp").click();
  srow.append(sj, st, im); share.appendChild(srow); p.appendChild(share);
  tabs(p);
  const top = document.createElement("div"); top.className = "top"; p.appendChild(top);
  if (tab === "mine") {
    top.textContent = a.length ? `저장된 대화 ${a.length}개 (이 브라우저에만 저장, 최대 ${MAXC}개)` : "저장된 대화가 없어요.";
    for (const c of a) {
      const it = document.createElement("div"); it.className = "it" + (conv && c.sid === conv.sid ? " cur" : "");
      const n = c.turns.filter(t => t.role === "user").length;
      const sp = document.createElement("span"); sp.textContent = convTitle(c);
      const sm = document.createElement("small"); sm.textContent = `${stamp(c.started)} · ${n}턴`;
      const op = document.createElement("button"); op.type = "button"; op.textContent = "열기";
      op.onclick = () => { if (busy) return; conv = c; sid = c.sid; viewOnly = false; showConv(c); p.hidden = true; };
      const rn = document.createElement("button"); rn.type = "button"; rn.textContent = "이름 바꾸기"; rn.onclick = () => renameConv(c.sid);
      const dl = document.createElement("button"); dl.type = "button"; dl.textContent = "받기"; dl.onclick = () => dlConv(c);
      const rm = document.createElement("button"); rm.type = "button"; rm.textContent = "삭제";
      rm.onclick = () => { if (!confirm(`'${convTitle(c)}' 대화를 지울까요? (팀 기록에서도 지워져요)`)) return; saveAll(loadAll().filter(x => x.sid !== c.sid)); api("/api/chats", { method: "POST", body: JSON.stringify({ delete: c.sid }) }).catch(() => {}); renderPanel(); };
      it.append(sp, sm, op, rn, dl, rm); p.appendChild(it);
    }
    return;
  }
  top.textContent = "팀 기록을 불러오는 중…";
  let d; try { d = await api("/api/chats"); } catch (e) { d = { ok: false, error: "서버에 연결하지 못했어요." }; }
  if (tab !== "team" || p.hidden) return;
  if (!d.ok) { top.textContent = d.shared === false ? "공유 저장소가 아직 연결되지 않았어요. (Vercel에 Upstash Redis 연결 필요)" : (d.error || "불러오지 못했어요."); return; }
  top.textContent = d.items.length ? `팀 대화 ${d.items.length}개 (모든 브라우저에서 보여요)` : "팀 기록이 아직 없어요.";
  const full = async it => { const r = await api("/api/chats?sid=" + encodeURIComponent(it.sid)); return r.conv; };
  for (const it of d.items) {
    const row = document.createElement("div"); row.className = "it" + (conv && it.sid === conv.sid ? " cur" : "");
    const w = document.createElement("b"); w.textContent = it.author || "이름 없음";
    const sp = document.createElement("span"); sp.textContent = ((it.name || it.first || "").replace(/\s+/g, " ")) || "이름 없는 대화";
    const sm = document.createElement("small"); sm.textContent = `${stamp(it.started)} · ${it.n}턴`;
    const op = document.createElement("button"); op.type = "button"; op.textContent = "열기";
    op.onclick = async () => { if (busy) return; const c = await full(it); if (!c) return; if (c.sid === sid) { viewOnly = false; showConv(c); } else { viewOnly = true; showConv(c, true); } p.hidden = true; };
    const dl = document.createElement("button"); dl.type = "button"; dl.textContent = "받기";
    dl.onclick = async () => { const c = await full(it); if (c) dlConv(c); };
    row.append(w, sp, sm, op, dl);
    if (currentProfile && it.author === currentProfile.name) {
      const rm = document.createElement("button"); rm.type = "button"; rm.textContent = "삭제";
      rm.onclick = async () => { if (!confirm("이 대화를 팀 기록에서 지울까요?")) return; await api("/api/chats", { method: "POST", body: JSON.stringify({ delete: it.sid }) }); renderPanel(); };
      row.appendChild(rm);
    }
    p.appendChild(row);
  }
}
ensureProfiles(); newSession(); add("sys", "새 대화를 시작했어요. 대화는 자동 저장되고 '기록'의 팀 기록에서 다른 브라우저의 대화도 볼 수 있어요.");
window.addEventListener("beforeunload", () => persist());
$("new").onclick = () => { if (busy) return; const saved = endSession(); $("log").innerHTML = ""; newSession(); add("sys", saved ? `이전 대화 '${saved}'은(는) 기록에 자동 저장됐어요. 새 대화를 시작했어요.` : "새 대화를 시작했어요."); $("q").focus(); };
$("dl").onclick = () => { if (!conv.turns.length) { add("sys", "아직 저장할 대화가 없어요."); return; } dlConv(conv); };
$("hist").onclick = () => { const p = $("panel"); p.hidden = !p.hidden; if (!p.hidden) renderPanel(); };
$("prof").onclick = () => { const p = $("panel"); p.hidden = !p.hidden; if (!p.hidden) renderPanel(); };
$("imp").addEventListener("change", e => { const f = e.target.files && e.target.files[0]; e.target.value = ""; handleImportFile(f); });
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
    if (d.ok) { addAnswer(d.text, d.seconds, at, d.tools); conv.turns.push({ role: "ai", text: d.text, seconds: d.seconds, at, tools: Array.isArray(d.tools) ? d.tools : [] }); }
    else { add("err", d.error || "실패했어요."); conv.turns.push({ role: "err", text: d.error || "실패했어요.", at }); }
  } catch (err) { wait.remove(); add("err", "서버에 연결하지 못했어요."); conv.turns.push({ role: "err", text: "서버에 연결하지 못했어요.", at: now() }); }
  persist();
  clearInterval(tick); busy = false; $("send").disabled = false; $("q").focus();
};
</script>
</body>
</html>
"""
