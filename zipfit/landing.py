"""서버 첫 화면(/): 집핏 소개, 4단계 도구, 연결 상태, 방 찾기 체험."""

LANDING_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 ZipFit 도구 서버</title>
<style>
  :root { --ink:#1b1f2a; --sub:#5f6577; --line:#e4e7ef; --bg:#f6f7fb; --accent:#3b5bfd; --ok:#13a36b; --bad:#d64545; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif;
         color:var(--ink); background:var(--bg); line-height:1.55; }
  main { max-width:880px; margin:0 auto; padding:40px 20px 64px; }
  header h1 { font-size:28px; margin:0 0 6px; letter-spacing:-0.02em; }
  header h1 span { color:var(--accent); }
  header p { margin:0; color:var(--sub); }
  .status { display:flex; gap:10px; align-items:center; margin:22px 0 28px; padding:12px 16px; background:#fff;
            border:1px solid var(--line); border-radius:12px; font-size:14px; flex-wrap:wrap; }
  .dot { width:10px; height:10px; border-radius:50%; background:#c9ccd6; flex:none; }
  .dot.ok { background:var(--ok); } .dot.bad { background:var(--bad); }
  h2 { font-size:17px; margin:30px 0 12px; }
  .steps { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:12px; }
  .step { background:#fff; border:1px solid var(--line); border-radius:12px; padding:16px; }
  .step b { display:block; font-size:13px; color:var(--accent); margin-bottom:4px; }
  .step h3 { margin:0 0 6px; font-size:16px; }
  .step p { margin:0 0 8px; font-size:14px; color:var(--sub); }
  code { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:12.5px; background:#eef0f7;
         padding:2px 6px; border-radius:6px; }
  .try { background:#fff; border:1px solid var(--line); border-radius:12px; padding:18px; }
  .row { display:grid; grid-template-columns:2fr 1fr 1fr auto; gap:8px; }
  label { font-size:12px; color:var(--sub); display:block; margin-bottom:4px; }
  input { width:100%; padding:10px 12px; border:1px solid var(--line); border-radius:8px; font-size:15px; }
  button { padding:10px 18px; border:0; border-radius:8px; background:var(--accent); color:#fff; font-size:15px;
           cursor:pointer; align-self:end; height:43px; }
  button:disabled { opacity:.5; cursor:default; }
  pre { white-space:pre-wrap; word-break:break-word; background:var(--bg); border-radius:8px; padding:14px;
        font-family:inherit; font-size:14px; margin:14px 0 0; min-height:20px; }
  pre:empty { display:none; }
  pre a { color:var(--accent); }
  .info { font-size:14px; color:var(--sub); }
  .info div { margin:4px 0; }
  footer { margin-top:36px; font-size:12px; color:var(--sub); }
  @media (max-width:640px) { .row { grid-template-columns:1fr 1fr; } .row .place { grid-column:1 / -1; } button { grid-column:1 / -1; } }
</style>
</head>
<body>
<main>
  <header>
    <h1><span>집핏</span> ZipFit 도구 서버</h1>
    <p>대학생과 학부모가 학교 근처 자취방을 구해 계약을 마칠 때까지, Be My Agent 빌더의 집핏 에이전트가 쓰는 도구 모음이에요.</p>
  </header>

  <div class="status"><span class="dot" id="dot"></span><span id="status">연결 상태를 확인하고 있어요…</span></div>

  <h2>4단계 흐름</h2>
  <div class="steps">
    <div class="step"><b>1단계</b><h3>방 찾기</h3><p>학교·예산·입주일로 신촌·홍대권 매물을 골라 순위를 매기고, 카카오맵 실제 경로 시간과 주변 실거래 시세를 보여 줘요.</p><code>search_rooms</code> <code>get_room</code> <code>compare_market_price</code></div>
    <div class="step"><b>2단계</b><h3>계약 전 점검 + 부모님 확인</h3><p>등기부 내용과 건축물대장(주소로 자동 조회)으로 안전 / 확인 필요 / 위험을 판정하고 부모님께 보낼 카드를 만들어요.</p><code>precheck_contract</code></div>
    <div class="step"><b>3단계</b><h3>계약서</h3><p>중도 퇴실, 근저당, 부모님 송금 같은 상황에 맞는 특약 문구와 계약일 확인 목록을 줘요.</p><code>draft_special_terms</code></div>
    <div class="step"><b>4단계</b><h3>계약 후 처리</h3><p>전월세 신고·전입신고·월세·재계약 통보 일정을 만들고, 청년월세·주거안정장학금 자격을 확인해요.</p><code>plan_after_contract</code> <code>check_housing_support</code></div>
    <div class="step"><b>모든 단계</b><h3>문의문·요약</h3><p>방 비교 요약, 그 방에 맞춘 중개사 문의, 시세를 근거로 한 가격 조정, 계약 전 서류 요청, 계약 한 장 요약, 집주인에게 보낼 문자를 정해진 틀로 만들어요.</p><code>write_document</code></div>
  </div>

  <h2>방 찾기 체험</h2>
  <div class="try">
    <div class="row">
      <div class="place"><label for="place">학교·역·동</label><input id="place" value="연세대"></div>
      <div><label for="dep">보증금 상한(만원)</label><input id="dep" type="number" value="1000"></div>
      <div><label for="mon">월세+관리비 상한(만원)</label><input id="mon" type="number" value="70"></div>
      <button id="go">찾기</button>
    </div>
    <pre id="out"></pre>
  </div>

  <h2>연결 정보</h2>
  <div class="info">
    <div>MCP 주소(Streamable HTTP): <code id="mcpurl">/mcp</code></div>
    <div>상태 확인: <a href="/healthz">/healthz</a></div>
    <div>지도로 보기: <a href="/app">집핏 지도</a></div>
  </div>
  <footer>매물 정보는 집핏 데이터 기준이에요. 이동 시간은 카카오맵이 연결되면 실제 경로, 아니면 직선거리 추정이에요. 계약 점검 결과는 법률 자문이 아니라 점검표예요.</footer>
</main>
<script>
const $ = (id) => document.getElementById(id);
$("mcpurl").textContent = location.origin + "/mcp";
fetch("/healthz").then(r => r.json()).then(d => {
  $("dot").className = "dot " + (d.ok && d.rooms ? "ok" : "bad");
  $("status").textContent = d.ok && d.rooms
    ? `정상 작동 중 · 매물 ${d.rooms}개 불러옴 · 카카오맵 ${d.integrations && d.integrations.kakao_map ? "연결됨" : "미연결"} · 공공데이터 ${d.integrations && d.integrations.data_go_kr ? "연결됨" : "미연결"}`
    : `매물을 불러오지 못했어요${d.last_error ? " (" + d.last_error + ")" : ""}`;
}).catch(() => { $("dot").className = "dot bad"; $("status").textContent = "서버에 연결하지 못했어요"; });

function render(text) {
  const esc = text.replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  return esc.replace(/https?:\\/\\/[^\\s)]+/g, u => `<a href="${u}" target="_blank" rel="noopener">${u.length > 60 ? "지도에서 열기" : u}</a>`);
}
$("go").onclick = async () => {
  $("go").disabled = true; $("out").textContent = "찾고 있어요…";
  const args = { place: $("place").value.trim() || null, top_n: 3 };
  if ($("dep").value) args.max_deposit_manwon = Number($("dep").value);
  if ($("mon").value) args.max_monthly_manwon = Number($("mon").value);
  try {
    const r = await fetch("/mcp", { method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: "search_rooms", arguments: args } }) });
    const d = await r.json();
    const sc = d.result && d.result.structuredContent;
    $("out").innerHTML = render(sc ? sc.display_text : (d.error ? d.error.message : "결과를 읽지 못했어요"));
  } catch (e) { $("out").textContent = "요청에 실패했어요. 잠시 뒤 다시 시도해 주세요."; }
  $("go").disabled = false;
};
</script>
</body>
</html>
"""
