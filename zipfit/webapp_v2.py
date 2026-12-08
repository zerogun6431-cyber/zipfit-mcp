"""집핏 웹 개편안 (/v2): 매물 확정 전(탐색) / 확정 후(계약 진행) 두 화면.

- 확정 전: 조건 입력 → search_rooms 추천(시세·주의 배지) → 매물 팝업(부모님 점검사항, 맞춤 중개사 문의, 비교함, 이 방으로 진행)
- 확정 후: 고정된 방 카드 + 4단계(방 보러 가기 · 서류 확인 · 계약 · 잔금·전입신고) 체크리스트와 문서 시트.
  집핏이 돕는 범위는 계약을 무사히 마치는 것(잔금 송금과 전입신고·확정일자)까지다. 거주·퇴실은 다루지 않는다.
- 데이터는 기존 집핏 MCP 도구(/mcp)와 /api/rooms를 그대로 부른다. 진행 상태는 브라우저(localStorage)에만 둔다.
- 맞춤 문의 질문 고르기와 부모님 점검사항 구성은 지금은 화면(JS)에서 만든다. 확정되면 MCP 도구로 옮긴다.
"""
from __future__ import annotations

import json
from typing import Iterable

from .webapp import KAKAO_SDK_VERSION, js_key, place_names


def v2_html(dongs: Iterable[str] = ()) -> str:
    cfg = {"kakaoKey": js_key(), "sdk": KAKAO_SDK_VERSION, "places": place_names(dongs)}
    return V2_HTML.replace("__CONFIG__", json.dumps(cfg, ensure_ascii=False).replace("<", "\\u003c"))


V2_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 ZipFit · 자취방 찾기부터 계약까지</title>
<style>
  :root { --ink:#1b1f2a; --sub:#5f6577; --mute:#8a90a2; --line:#e4e7ef; --bg:#f6f7fb; --accent:#3b5bfd; --accent-weak:#eef1ff;
          --good:#0f8a5f; --good-weak:#e6f6ef; --warn:#b45309; --warn-weak:#fdf3e2; --bad:#c92a2a; --bad-weak:#fdecec; --kakao:#fee500; }
  * { box-sizing:border-box; }
  html, body { height:100%; margin:0; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; color:var(--ink);
         background:#fff; line-height:1.5; display:flex; flex-direction:column; font-size:14px; }
  button { font:inherit; }
  header { display:flex; align-items:center; gap:14px; padding:10px 18px; border-bottom:1px solid var(--line); flex:none; }
  header h1 { margin:0; font-size:20px; letter-spacing:-0.02em; } header h1 a { color:var(--accent); text-decoration:none; }
  .modes { display:flex; align-items:center; gap:6px; font-size:13px; }
  .modes span { padding:4px 10px; border-radius:999px; background:var(--bg); color:var(--mute); font-weight:600; }
  .modes span.on { background:var(--accent); color:#fff; }
  .modes i { color:var(--mute); font-style:normal; }
  header .right { margin-left:auto; font-size:12.5px; color:var(--sub); } header .right a { color:var(--sub); }
  .tag { font-size:11px; font-weight:700; color:var(--accent); border:1px solid var(--accent); border-radius:6px; padding:0 5px; }
  .layout { flex:1; display:grid; grid-template-columns:minmax(0,1fr) 430px; min-height:0; }
  .main { position:relative; min-height:0; background:#e9ecf3; overflow:hidden; }
  #map { width:100%; height:100%; }
  .nomap { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; text-align:center; padding:24px 24px 24px 380px; color:var(--sub); }
  .nomap[hidden] { display:none; }
  .side { border-left:1px solid var(--line); min-height:0; overflow-y:auto; overflow-x:hidden; background:#fff; display:flex; flex-direction:column; }
  .sec { padding:16px 18px; border-bottom:1px solid var(--line); }
  .sec h2 { margin:0 0 10px; font-size:15px; display:flex; align-items:center; gap:8px; }
  .sec h2 small { color:var(--sub); font-weight:500; font-size:12.5px; }
  /* 지도 표시 */
  .dot { width:10px; height:10px; border-radius:50%; background:#8d93a5; border:1.5px solid #fff; opacity:.85; cursor:pointer; box-shadow:0 0 2px rgba(0,0,0,.35); }
  .num { width:30px; height:30px; border-radius:50% 50% 50% 0; transform:rotate(-45deg); background:var(--accent); border:2px solid #fff;
         box-shadow:0 2px 6px rgba(0,0,0,.3); cursor:pointer; display:flex; align-items:center; justify-content:center; }
  .num span { transform:rotate(45deg); color:#fff; font-weight:800; font-size:14px; }
  .num.active { background:#1f3bd6; width:36px; height:36px; }
  .placelabel { background:#1b1f2a; color:#fff; border-radius:6px; padding:3px 9px; font-size:12px; font-weight:700; white-space:nowrap; }
  /* 조건 입력 */
  .form { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:10px; }
  .form > *, .inline > * { min-width:0; }
  .form .full { grid-column:1 / -1; }
  label.f { display:flex; flex-direction:column; gap:4px; font-size:12px; color:var(--sub); }
  label.f input, label.f select { width:100%; min-width:0; height:38px; border:1px solid #d4d8e3; border-radius:9px; padding:0 10px; font:inherit; font-size:14px; color:var(--ink); background:#fff; }
  .chips { display:flex; flex-wrap:wrap; gap:6px; }
  .chipbtn { border:1px solid #d4d8e3; background:#fff; border-radius:999px; padding:4px 11px; font-size:12.5px; cursor:pointer; color:var(--ink); }
  .chipbtn.on { background:var(--accent-weak); border-color:var(--accent); color:#2a3db5; font-weight:600; }
  .check { display:flex; align-items:center; gap:6px; font-size:13px; color:var(--ink); }
  .btn { height:42px; border-radius:10px; border:0; background:var(--accent); color:#fff; font-weight:700; cursor:pointer; padding:0 16px; }
  .btn.line { background:#fff; border:1px solid #d4d8e3; color:var(--ink); }
  .btn.dark { background:var(--ink); }
  .btn.kakao { background:var(--kakao); color:#191919; }
  .btn.sm { height:34px; font-size:13px; padding:0 12px; border-radius:8px; }
  .btn:disabled { opacity:.5; cursor:default; }
  .btn.wide { width:100%; }
  .summary { display:flex; flex-wrap:wrap; gap:6px; font-size:12.5px; }
  .summary span { background:var(--bg); border-radius:6px; padding:2px 8px; }
  .linkbtn { border:0; background:none; color:var(--accent); cursor:pointer; padding:0; font-size:12.5px; }
  /* 추천 목록 */
  .item { border:1px solid var(--line); border-radius:12px; padding:12px 14px; margin-bottom:10px; cursor:pointer; }
  .item:hover, .item.active { border-color:var(--accent); }
  .item .top { display:flex; align-items:center; gap:8px; }
  .item .rk { flex:none; width:24px; height:24px; border-radius:50%; background:var(--accent); color:#fff; font-weight:800; font-size:13px;
              display:flex; align-items:center; justify-content:center; }
  .item .t { font-weight:700; } .item .id { color:var(--mute); font-size:12px; }
  .item .p { margin:6px 0 4px; } .item .p b { font-size:15px; }
  .item .meta { color:var(--sub); font-size:12.5px; }
  .badges { display:flex; flex-wrap:wrap; gap:5px; margin-top:8px; }
  .bd { font-size:11.5px; font-weight:700; border-radius:6px; padding:1px 7px; background:var(--bg); color:var(--sub); }
  .bd.good { background:var(--good-weak); color:var(--good); } .bd.warn { background:var(--warn-weak); color:var(--warn); }
  .bd.bad { background:var(--bad-weak); color:var(--bad); } .bd.info { background:var(--accent-weak); color:#2a3db5; }
  .item .acts { display:flex; gap:6px; margin-top:10px; }
  .empty { color:var(--sub); font-size:13px; }
  /* 비교함 */
  .tray { position:sticky; bottom:0; background:#fff; border-top:1px solid var(--line); padding:12px 18px; display:flex; align-items:center; gap:8px; margin-top:auto; }
  .tray .ids { flex:1; display:flex; gap:6px; flex-wrap:wrap; font-size:12.5px; }
  .tray .ids span { background:var(--accent-weak); color:#2a3db5; border-radius:999px; padding:2px 6px 2px 10px; font-weight:600; }
  .tray .ids span button { border:0; background:none; color:#2a3db5; cursor:pointer; padding:0 2px 0 4px; }
  /* 매물 팝업 */
  .card { position:absolute; left:14px; top:14px; width:350px; max-height:calc(100% - 28px); overflow-y:auto; background:#fff; border-radius:16px;
          box-shadow:0 8px 28px rgba(0,0,0,.16); z-index:20; }
  .card[hidden] { display:none; }
  .photo { height:120px; background:linear-gradient(135deg,#e7e3fb,#e3e9fd); display:flex; align-items:center; justify-content:center; color:#8a8fb0; font-size:12.5px; }
  .card .body { padding:14px 16px 16px; position:relative; }
  .x { position:absolute; right:10px; top:8px; border:0; background:none; font-size:22px; line-height:1; cursor:pointer; color:var(--sub); }
  .card h3 { margin:0 28px 2px 0; font-size:16px; } .card h3 small { color:var(--mute); font-weight:500; margin-left:4px; font-size:12.5px; }
  .price { font-size:19px; font-weight:800; letter-spacing:-0.02em; margin:2px 0 6px; }
  .rows { border-top:1px solid var(--line); margin-top:10px; }
  .r { display:grid; grid-template-columns:78px 1fr; gap:8px; padding:7px 0; border-bottom:1px solid var(--line); font-size:13.5px; }
  .r .k { color:var(--sub); }
  .opt { display:inline-block; background:var(--accent-weak); color:#3044b8; border-radius:999px; padding:0 8px; font-size:12px; margin:0 4px 4px 0; }
  .opt.miss { background:var(--bad-weak); color:var(--bad); text-decoration:line-through; }
  .stack { display:grid; gap:8px; margin-top:12px; }
  .two { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .note { font-size:12px; color:var(--sub); margin-top:10px; }
  /* 진행 화면 */
  .progress { position:absolute; inset:0; overflow-y:auto; background:var(--bg); padding:22px 26px 40px; }
  .progress[hidden] { display:none; }
  .panel { max-width:760px; margin:0 auto; }
  .panel .eyebrow { font-size:12.5px; color:var(--accent); font-weight:700; }
  .panel h2 { margin:2px 0 4px; font-size:22px; letter-spacing:-0.02em; }
  .panel .desc { color:var(--sub); margin:0 0 16px; }
  .box { background:#fff; border:1px solid var(--line); border-radius:14px; padding:16px 18px; margin-bottom:14px; }
  .box h4 { margin:0 0 10px; font-size:14.5px; display:flex; align-items:center; gap:8px; }
  .box h4 .cnt { color:var(--sub); font-weight:500; font-size:12.5px; }
  .todo { display:flex; align-items:flex-start; gap:9px; padding:7px 0; border-bottom:1px dashed var(--line); }
  .todo:last-child { border-bottom:0; }
  .todo input { margin-top:3px; width:16px; height:16px; accent-color:var(--accent); flex:none; }
  .todo .why { display:block; color:var(--mute); font-size:12px; }
  .todo.done .what { color:var(--mute); text-decoration:line-through; }
  .actions { display:grid; grid-template-columns:repeat(auto-fill,minmax(210px,1fr)); gap:10px; }
  .act { text-align:left; background:#fff; border:1px solid var(--line); border-radius:12px; padding:12px 14px; cursor:pointer; }
  .act:hover { border-color:var(--accent); }
  .act b { display:block; font-size:14px; } .act span { color:var(--sub); font-size:12.5px; }
  .inline { display:grid; grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); gap:10px; margin-bottom:12px; }
  .pin { padding:14px 18px; border-bottom:1px solid var(--line); background:var(--accent-weak); }
  .pin .lbl { font-size:12px; color:#2a3db5; font-weight:700; }
  .pin .t { font-weight:800; font-size:16px; margin-top:2px; } .pin .p { margin:2px 0 8px; }
  .steps { list-style:none; margin:0; padding:8px 0; }
  .steps li { display:grid; grid-template-columns:30px 1fr auto; gap:10px; align-items:center; padding:10px 18px; cursor:pointer; position:relative; }
  .steps li:hover { background:var(--bg); }
  .steps li.on { background:var(--accent-weak); }
  .steps .n { width:26px; height:26px; border-radius:50%; border:2px solid #cfd4e2; color:var(--mute); font-weight:800; font-size:12.5px;
              display:flex; align-items:center; justify-content:center; background:#fff; position:relative; z-index:1; }
  .steps li.on .n { border-color:var(--accent); color:var(--accent); }
  .steps li.done .n { border-color:var(--good); background:var(--good); color:#fff; }
  .steps li:not(:last-child)::after { content:""; position:absolute; left:30px; top:36px; bottom:-10px; width:2px; background:#e1e4ee; }
  .steps .nm { font-weight:700; } .steps .sub { display:block; color:var(--sub); font-size:12px; font-weight:400; }
  .dday { font-size:12px; font-weight:800; color:var(--accent); }
  .dday.past { color:var(--mute); }
  .verdict { display:inline-block; font-weight:800; border-radius:8px; padding:3px 10px; font-size:14px; }
  .verdict.안전 { background:var(--good-weak); color:var(--good); } .verdict.확인 { background:var(--warn-weak); color:var(--warn); }
  .verdict.위험 { background:var(--bad-weak); color:var(--bad); }
  .finding { padding:6px 0; border-bottom:1px solid var(--line); font-size:13.5px; } .finding:last-child { border-bottom:0; }
  .lvl { font-size:11.5px; font-weight:800; margin-right:6px; }
  .lvl.안전 { color:var(--good); } .lvl.확인 { color:var(--warn); } .lvl.위험 { color:var(--bad); }
  /* 시트 */
  .veil { position:fixed; inset:0; background:rgba(15,18,30,.42); z-index:80; display:flex; align-items:center; justify-content:center; padding:20px; }
  .veil[hidden] { display:none; }
  .sheet { background:#fff; border-radius:18px; width:min(620px,100%); max-height:min(86vh,860px); display:flex; flex-direction:column; overflow:hidden; }
  .sheet .hd { padding:16px 20px 12px; border-bottom:1px solid var(--line); position:relative; }
  .sheet .hd h3 { margin:0; font-size:17px; } .sheet .hd p { margin:2px 0 0; color:var(--sub); font-size:12.5px; }
  .sheet .bd2 { padding:14px 20px; overflow-y:auto; flex:1; }
  .sheet .ft { padding:12px 20px; border-top:1px solid var(--line); display:flex; gap:8px; justify-content:flex-end; flex-wrap:wrap; }
  .grp { margin-bottom:16px; } .grp h5 { margin:0 0 6px; font-size:13.5px; display:flex; gap:6px; align-items:center; }
  .grp ul { margin:0; padding-left:18px; } .grp li { margin:4px 0; }
  .kv { display:grid; grid-template-columns:110px 1fr; gap:6px 10px; font-size:13.5px; }
  .kv .k { color:var(--sub); }
  .q { display:flex; gap:9px; align-items:flex-start; padding:8px 0; border-bottom:1px dashed var(--line); }
  .q input { margin-top:3px; width:16px; height:16px; accent-color:var(--accent); flex:none; }
  .q .why { display:block; font-size:12px; color:var(--mute); }
  .preview { white-space:pre-wrap; background:var(--bg); border-radius:10px; padding:12px 14px; font-size:13.5px; margin-top:12px; }
  .term { padding:8px 0; border-bottom:1px solid var(--line); font-size:13.5px; } .term:last-child { border-bottom:0; }
  .term b { font-size:12.5px; color:var(--accent); margin-right:4px; }
  .ev { display:grid; grid-template-columns:92px 1fr auto; gap:8px; padding:8px 0; border-bottom:1px solid var(--line); font-size:13.5px; align-items:start; }
  .ev .d { font-weight:700; } .ev a { font-size:12.5px; color:var(--accent); white-space:nowrap; }
  .ev small { display:block; color:var(--sub); font-size:12px; }
  .loading { color:var(--sub); font-size:13px; }
  .hint { color:var(--sub); font-size:12.5px; margin:0 0 10px; }
  label.f textarea { width:100%; min-height:96px; border:1px solid #d4d8e3; border-radius:9px; padding:8px 10px; font:inherit; font-size:13.5px; color:var(--ink); resize:vertical; }
  .row-btns { display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; align-items:center; }
  .result { margin-top:14px; border-top:1px solid var(--line); padding-top:12px; }
  .bundle { border:1px solid var(--line); border-radius:10px; padding:8px 12px; margin-top:10px; }
  .bundle .bh { display:flex; align-items:center; gap:8px; margin-bottom:2px; }
  .code { color:var(--mute); font-size:11px; margin-left:6px; }
  .nexta { color:#2a3db5; font-size:12.5px; margin-top:2px; }
  .ctable { width:100%; border-collapse:collapse; font-size:13px; table-layout:fixed; }
  .ctable th, .ctable td { border-bottom:1px solid var(--line); padding:8px 6px; text-align:left; vertical-align:top; }
  .ctable th { color:var(--sub); font-weight:600; width:76px; }
  .ctable thead td { font-weight:800; }
  .ctable .best { color:var(--good); font-weight:800; }
  details.more { margin-top:12px; } details.more summary { cursor:pointer; color:var(--accent); font-size:13px; }
  .toast { position:fixed; left:50%; bottom:28px; transform:translateX(-50%); background:#1b1f2a; color:#fff; padding:9px 16px; border-radius:10px;
           font-size:13px; z-index:99; opacity:0; transition:opacity .2s; pointer-events:none; }
  .toast.on { opacity:.95; }
  @media (max-width:900px) {
    body { display:block; height:auto; }
    header { flex-wrap:wrap; } header .right { margin-left:0; width:100%; }
    .layout { display:flex; flex-direction:column; }
    .main { height:52vh; flex:none; }
    .main.tall { height:auto; min-height:60vh; }
    .progress { position:static; }
    .nomap { padding:24px; }
    .card { position:fixed; left:0; right:0; top:auto; bottom:0; width:auto; max-height:78vh; border-radius:18px 18px 0 0; z-index:60; box-shadow:0 -6px 24px rgba(0,0,0,.18); }
    .photo { display:none; }
    .side { border-left:0; border-top:1px solid var(--line); order:-1; }
    body.explore .side { order:0; }
    .veil { align-items:flex-end; padding:0; }
    .sheet { border-radius:18px 18px 0 0; max-height:92vh; }
    .row-mobile { display:block; }
  }
</style>
</head>
<body class="explore">
<header>
  <h1><a href="/v2">집핏</a></h1>
  <div class="modes" aria-label="진행 단계"><span id="m1" class="on">1 방 찾기</span><i>›</i><span id="m2">2 계약 진행</span></div>
  <span class="tag">개편안 시안</span>
  <div class="right">대화로 물어보기는 <a href="/app">간단 모드</a> · 카카오톡 집핏</div>
</header>
<div class="layout">
  <div class="main" id="main">
    <div id="map"></div>
    <div class="nomap" id="nomap" hidden></div>
    <div class="card" id="card" hidden></div>
    <div class="progress" id="progress" hidden></div>
  </div>
  <aside class="side" id="side"></aside>
</div>
<div class="veil" id="veil" hidden><div class="sheet" role="dialog" aria-modal="true" id="sheet"></div></div>
<div class="toast" id="toast"></div>
<script>
const CONFIG = __CONFIG__;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const DEFAULT_CENTER = { lat: 37.5552, lng: 126.9369 };
const APPLIANCES = ["에어컨", "냉장고", "세탁기", "건조기", "가스레인지", "인덕션", "전자레인지", "TV", "비데", "도어락"];
const OPTIONS = ["세탁기", "에어컨", "냉장고", "침대", "책상", "옷장", "인덕션", "전자레인지"];
const STEPS = [
  { key: "visit", name: "방 보러 가기", sub: "현장 확인" },
  { key: "docs", name: "서류 확인", sub: "등기부·건축물대장 점검" },
  { key: "contract", name: "계약", sub: "조건 정리·특약·서명" },
  { key: "movein", name: "잔금·전입신고", sub: "송금·전입신고·확정일자" },
];
const STORE_KEY = "zipfit.v2";
const S = {
  pins: [], byId: new Map(), details: new Map(), market: new Map(), map: null, layer: [], placeLayer: [],
  results: [], place: null, active: null, searching: false,
  // 아래는 브라우저에 저장
  profile: { place: "연세대", dep: 1000, mon: 70, moveIn: "", months: 12, options: [], noBasement: true },
  compare: [], confirmed: null, step: 0, checks: {}, dates: { contract: "", moveIn: "" }, deal: {},
};

/* ---------- 공통 ---------- */
function load() {
  try { const d = JSON.parse(localStorage.getItem(STORE_KEY) || "null"); if (d) for (const k of ["profile", "compare", "confirmed", "step", "checks", "dates", "deal"]) if (d[k] !== undefined) S[k] = d[k]; } catch (e) {}
}
function save() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify({ profile: S.profile, compare: S.compare, confirmed: S.confirmed, step: S.step, checks: S.checks, dates: S.dates, deal: S.deal })); } catch (e) {}
}
function money(m) {
  if (m == null) return "확인 필요";
  const v = Math.round(m), eok = Math.floor(Math.abs(v) / 10000), rest = Math.abs(v) % 10000;
  if (!eok) return rest.toLocaleString() + "만원";
  return rest ? `${eok}억 ${rest.toLocaleString()}만원` : `${eok}억원`;
}
function toast(t) { const el = $("toast"); el.textContent = t; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 2200); }
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select(); const ok = document.execCommand("copy"); ta.remove(); return ok; }
}
async function tool(name, args) {
  const r = await fetch("/mcp", { method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }) });
  const d = await r.json();
  if (!d.result) throw new Error(d.error ? d.error.message : "도구 호출 실패");
  return d.result.structuredContent || JSON.parse(d.result.content[0].text);
}
async function kakaoShare(text, url, buttonTitle) {
  text = text.length > 200 ? text.slice(0, 199) + "…" : text;
  if (window.Kakao && Kakao.isInitialized && Kakao.isInitialized()) {
    try { Kakao.Share.sendDefault({ objectType: "text", text, link: { mobileWebUrl: url, webUrl: url }, buttonTitle }); return; } catch (e) {}
  }
  if (navigator.share) { try { await navigator.share({ title: "집핏", text, url }); return; } catch (e) { if (e.name === "AbortError") return; } }
  toast(await copy(text + "\n" + url) ? "보낼 내용을 복사했어요. 카톡에 붙여 넣어 보내세요." : "복사하지 못했어요.");
}
function linkify(t) { return esc(t).replace(/https?:\/\/[^\s)]+/g, u => `<a href="${u}" target="_blank" rel="noopener">${u.includes("/app?") ? "지도에서 보기" : "링크 열기"}</a>`); }
async function detail(id) {
  if (!S.details.has(id)) S.details.set(id, fetch("/api/rooms?ids=" + encodeURIComponent(id)).then(r => r.json()).then(d => d.rooms[0]));
  return S.details.get(id);
}
function parseList(v) {  // 매물 원본의 옵션·인근역은 "['a', 'b']" 문자열일 수 있다
  if (Array.isArray(v)) return v;
  if (typeof v === "string") { try { return JSON.parse(v.replace(/'/g, '"')); } catch (e) { return []; } }
  return [];
}
function parseDict(v) {
  if (v && typeof v === "object") return v;
  if (typeof v === "string") { try { return JSON.parse(v.replace(/'/g, '"').replace(/None/g, "null")); } catch (e) { return {}; } }
  return {};
}
function areaM2(d) { const m = String(d["면적"] || "").match(/([\d.]+)\s*㎡/); return m ? parseFloat(m[1]) : null; }
function days(a, b) { return Math.round((Date.parse(b) - Date.parse(a)) / 864e5); }
function today() { return ymd(new Date()); }
function md(s) { return s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : ""; }
function ymd(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function ddayText(dateStr) { if (!dateStr) return ""; const n = days(today(), dateStr); return n > 0 ? `D-${n}` : n === 0 ? "D-DAY" : `D+${-n}`; }
function priceLine(x) { return x.deal === "전세" ? `전세 ${money(x.deposit_manwon ?? x.deposit)}` : `보증금 ${money(x.deposit_manwon ?? x.deposit)} · 월세 ${money(x.rent_manwon ?? x.rent)}`; }

/* ---------- 지도 ---------- */
function overlay(lat, lng, el, z, yAnchor) { const ov = new kakao.maps.CustomOverlay({ position: new kakao.maps.LatLng(lat, lng), content: el, zIndex: z, yAnchor: yAnchor ?? 0.5 }); ov.setMap(S.map); return ov; }
function drawRooms() {
  if (!S.map) return;
  for (const o of S.layer) o.setMap(null); S.layer = [];
  const picks = S.results.map(x => x.room_id), set = new Set(picks);
  for (const p of S.pins) { if (set.has(p.id)) continue; const el = document.createElement("div"); el.className = "dot"; el.title = p.id; el.onclick = () => openCard(p.id); S.layer.push(overlay(p.lat, p.lng, el, 1)); }
  picks.forEach((id, i) => { const p = S.byId.get(id); if (!p) return; const el = document.createElement("div"); el.className = "num" + (id === S.active ? " active" : "");
    el.innerHTML = `<span>${i + 1}</span>`; el.onclick = () => openCard(id); S.layer.push(overlay(p.lat, p.lng, el, 10 + (id === S.active ? 5 : 0), 1.15)); });
}
function drawPlace() {
  if (!S.map) return;
  for (const o of S.placeLayer) o.setMap(null); S.placeLayer = [];
  if (!S.place) return;
  const el = document.createElement("div"); el.className = "placelabel"; el.textContent = S.place.name; S.placeLayer.push(overlay(S.place.lat, S.place.lng, el, 30, 1.6));
}
function focusMap() {
  if (!S.map) return;
  const pts = S.results.map(x => S.byId.get(x.room_id)).filter(Boolean).map(p => new kakao.maps.LatLng(p.lat, p.lng));
  if (S.place) pts.push(new kakao.maps.LatLng(S.place.lat, S.place.lng));
  const narrow = window.innerWidth < 900;
  if (pts.length > 1) { const b = new kakao.maps.LatLngBounds(); pts.forEach(x => b.extend(x)); S.map.setBounds(b, 60, 40, narrow ? 40 : 60, narrow ? 40 : 380); }
  else if (pts.length === 1) { S.map.setCenter(pts[0]); S.map.setLevel(4); }
}
function noMap(msg) { $("map").hidden = true; const n = $("nomap"); n.hidden = false; n.textContent = msg; }
function loadScript(src) { return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad; document.head.appendChild(s); }); }
async function loadKakao() {
  if (!CONFIG.kakaoKey) return noMap("지도는 카카오맵 JavaScript 키를 연결하면 보여요. 오른쪽에서 조건을 넣고 방을 찾아 보세요.");
  try { await loadScript("https://dapi.kakao.com/v2/maps/sdk.js?autoload=false&appkey=" + encodeURIComponent(CONFIG.kakaoKey));
        kakao.maps.load(() => { const c = DEFAULT_CENTER; S.map = new kakao.maps.Map($("map"), { center: new kakao.maps.LatLng(c.lat, c.lng), level: 5 });
          S.map.addControl(new kakao.maps.ZoomControl(), kakao.maps.ControlPosition.TOPRIGHT); drawPlace(); drawRooms(); focusMap(); }); }
  catch (e) { noMap("카카오맵을 불러오지 못했어요."); }
  loadScript(`https://t1.kakaocdn.net/kakao_js_sdk/${CONFIG.sdk}/kakao.min.js`).then(() => { if (window.Kakao && !Kakao.isInitialized()) Kakao.init(CONFIG.kakaoKey); }).catch(() => {});
}

/* ---------- 1. 확정 전: 탐색 ---------- */
function renderExplore() {
  document.body.className = "explore"; $("m1").className = "on"; $("m2").className = "";
  $("main").classList.remove("tall"); $("progress").hidden = true; $("map").hidden = !CONFIG.kakaoKey ? true : false;
  const p = S.profile;
  $("side").innerHTML = `
  <div class="sec">
    <h2>조건 <small>한 번 넣으면 문의·문서에 계속 써요</small></h2>
    <div class="form">
      <label class="f full">학교·자주 가는 곳<input id="f-place" list="places" value="${esc(p.place)}" placeholder="예: 연세대, 홍대입구역"></label>
      <datalist id="places">${CONFIG.places.slice(0, 400).map(n => `<option value="${esc(n)}">`).join("")}</datalist>
      <label class="f">보증금 상한(만원)<input id="f-dep" type="number" inputmode="numeric" value="${esc(p.dep ?? "")}" placeholder="부모님 지원 포함"></label>
      <label class="f">매달 상한(만원)<input id="f-mon" type="number" inputmode="numeric" value="${esc(p.mon ?? "")}" placeholder="월세+관리비"></label>
      <label class="f">입주 희망일<input id="f-move" type="date" value="${esc(p.moveIn)}"></label>
      <label class="f">계약 기간<select id="f-months">${[6, 12, 24].map(m => `<option value="${m}" ${+p.months === m ? "selected" : ""}>${m === 6 ? "6개월(한 학기)" : m + "개월"}</option>`).join("")}</select></label>
      <div class="full"><div style="font-size:12px;color:var(--sub);margin-bottom:6px">꼭 있어야 하는 옵션</div>
        <div class="chips" id="f-opts">${OPTIONS.map(o => `<button type="button" class="chipbtn ${p.options.includes(o) ? "on" : ""}" data-o="${esc(o)}">${esc(o)}</button>`).join("")}</div></div>
      <label class="check full"><input type="checkbox" id="f-basement" ${p.noBasement ? "checked" : ""}> 반지하 제외</label>
      <button class="btn full" id="f-go">방 찾기</button>
    </div>
  </div>
  <div class="sec" id="results"><h2>추천</h2><div class="empty">조건을 넣고 '방 찾기'를 눌러 주세요.</div></div>
  <div class="tray" id="tray"></div>`;
  $("f-opts").querySelectorAll(".chipbtn").forEach(b => b.onclick = () => b.classList.toggle("on"));
  $("f-go").onclick = search;
  renderResults(); renderTray();
  if (S.map) setTimeout(() => { S.map.relayout(); focusMap(); }, 50);
}
function readProfile() {
  const num = v => v === "" ? null : Number(v);
  S.profile = { place: $("f-place").value.trim(), dep: num($("f-dep").value), mon: num($("f-mon").value), moveIn: $("f-move").value,
                months: Number($("f-months").value), options: [...$("f-opts").querySelectorAll(".on")].map(b => b.dataset.o), noBasement: $("f-basement").checked };
  save();
}
async function search() {
  readProfile();
  const p = S.profile, args = { top_n: 5, include_semi_basement: !p.noBasement };
  if (p.place) args.place = p.place;
  if (p.dep != null) args.max_deposit_manwon = p.dep;
  if (p.mon != null) args.max_monthly_manwon = p.mon;
  if (p.moveIn) args.move_in_by = p.moveIn;
  if (p.options.length) args.must_options = p.options;
  $("results").innerHTML = `<h2>추천</h2><div class="loading">찾고 있어요…</div>`; $("f-go").disabled = true;
  try {
    const r = await tool("search_rooms", args);
    S.results = r.items || [];
    S.searchText = r.ok ? "" : (r.display_text || "");
    S.countText = r.count != null ? `${r.place ? r.place + " 기준 · " : ""}조건에 맞는 ${r.count}곳` : "";
    const u = r.map_link ? new URL(r.map_link) : null;
    S.place = u && u.searchParams.get("lat") && r.place ? { lat: +u.searchParams.get("lat"), lng: +u.searchParams.get("lng"), name: r.place } : null;
    if (!S.results.length) S.searchText = r.display_text || "조건에 맞는 방이 없어요.";
  } catch (e) { S.results = []; S.searchText = "잠시 문제가 생겼어요. 다시 시도해 주세요."; }
  $("f-go").disabled = false;
  renderResults(); drawPlace(); drawRooms(); focusMap();
  for (const x of S.results) loadMarket(x.room_id);
  if (S.results[0] && window.innerWidth >= 900) openCard(S.results[0].room_id);
  else if (S.results[0]) $("results").scrollIntoView({ behavior: "smooth" });
}
function cautionBadges(x, d) {
  const out = [];
  for (const c of x.cautions || []) {
    if (/반지하/.test(c)) out.push(["warn", "반지하"]);
    else if (/옥탑/.test(c)) out.push(["warn", "옥탑"]);
    else if (/등록한 지 (\d+)일/.test(c)) out.push(["warn", "등록 " + c.match(/등록한 지 (\d+)일/)[1] + "일"]);
    else if (/관리비 금액이 없/.test(c)) out.push(["warn", "관리비 미확인"]);
  }
  const pin = S.byId.get(x.room_id), m2 = d ? areaM2(d) : (pin && pin.pyeong ? pin.pyeong * 3.3058 : null);
  if (m2 && m2 < 14) out.push(["bad", "최저주거기준(14㎡) 미만"]);
  return out;
}
function marketBadge(id) {
  const m = S.market.get(id);
  if (m === undefined) return `<span class="bd" data-mk="${esc(id)}">시세 확인 중</span>`;
  if (!m || !m.ok || !m.verdict) return `<span class="bd" data-mk="${esc(id)}">시세 정보 없음</span>`;
  const cls = m.verdict === "싼 편" ? "good" : m.verdict === "비싼 편" ? "bad" : "info";
  return `<span class="bd ${cls}" data-mk="${esc(id)}">시세 ${esc(m.verdict)}</span>`;
}
async function loadMarket(id) {
  if (S.market.has(id)) return S.market.get(id);
  let m = null; try { m = await tool("compare_market_price", { room_id: id }); } catch (e) {}
  S.market.set(id, m);
  document.querySelectorAll(`[data-mk="${CSS.escape(id)}"]`).forEach(el => el.outerHTML = marketBadge(id));
  return m;
}
function renderResults() {
  const box = $("results"); if (!box) return;
  if (!S.results.length) { box.innerHTML = `<h2>추천</h2><div class="empty">${linkify(S.searchText || "조건을 넣고 '방 찾기'를 눌러 주세요.")}</div>`; return; }
  box.innerHTML = `<h2>추천 <small>${esc(S.countText || "")}</small></h2>` + S.results.map(x => `
    <div class="item ${x.room_id === S.active ? "active" : ""}" data-id="${esc(x.room_id)}">
      <div class="top"><span class="rk">${x.rank}</span><span class="t">${esc(x.title)}</span><span class="id">${esc(x.room_id)}</span></div>
      <div class="p"><b>${esc(priceLine(x))}</b>${x.deal === "전세" ? "" : ` · 관리비 ${esc(x.maint_manwon == null ? "미확인" : money(x.maint_manwon))}`}</div>
      <div class="meta">매달 ${esc(money(x.monthly_fixed_manwon))}${x.trip ? " · " + esc(x.trip.text) : ""}${x.pyeong ? " · " + esc(x.pyeong) + "평" : ""} · 입주 ${esc(x.move_in || "-")}</div>
      <div class="badges">${marketBadge(x.room_id)}${cautionBadges(x).map(([c, t]) => `<span class="bd ${c}">${esc(t)}</span>`).join("")}</div>
      <div class="acts"><button class="btn sm line" data-cmp="${esc(x.room_id)}">${S.compare.includes(x.room_id) ? "비교함에서 빼기" : "비교함 담기"}</button></div>
    </div>`).join("");
  box.querySelectorAll(".item").forEach(el => el.onclick = e => { if (e.target.closest("[data-cmp]")) return; openCard(el.dataset.id); });
  box.querySelectorAll("[data-cmp]").forEach(b => b.onclick = () => toggleCompare(b.dataset.cmp));
}
function toggleCompare(id) {
  const i = S.compare.indexOf(id);
  if (i >= 0) S.compare.splice(i, 1);
  else { if (S.compare.length >= 3) return toast("비교함에는 3곳까지 담을 수 있어요."); S.compare.push(id); }
  save(); renderResults(); renderTray(); if (S.active) openCard(S.active, true);
}
function renderTray() {
  const t = $("tray"); if (!t) return;
  if (!S.compare.length) { t.innerHTML = `<span class="empty">마음에 드는 방을 비교함에 담아 보세요(최대 3곳).</span>`; return; }
  t.innerHTML = `<div class="ids">${S.compare.map(id => `<span>${esc(id)}<button data-rm="${esc(id)}" aria-label="${esc(id)} 빼기">×</button></span>`).join("")}</div>
    <button class="btn sm" id="cmp-go" ${S.compare.length < 2 ? "disabled" : ""}>비교표 만들기</button>`;
  t.querySelectorAll("[data-rm]").forEach(b => b.onclick = () => toggleCompare(b.dataset.rm));
  if ($("cmp-go")) $("cmp-go").onclick = compareSheet;
}
async function compareSheet() {
  const ids = S.compare.slice(), months = +S.profile.months || 12, need = S.profile.options || [];
  sheet({ title: "방 비교표", sub: "부모님과 같이 보기 좋게 한 장으로 정리했어요. 초록색이 가장 나은 값이에요.", body: `<div class="loading">정리하고 있어요…</div>` });
  const ds = await Promise.all(ids.map(detail));
  await Promise.race([Promise.all(ids.map(loadMarket)), new Promise(r => setTimeout(r, 4000))]);
  const cols = ids.map((id, i) => { const d = ds[i], x = S.results.find(r => r.room_id === id) || { room_id: id, cautions: [] }, pin = S.byId.get(id) || {};
    return { id, d, x, monthly: d["월_고정비_만원"], dep: pin.deposit, trip: x.trip ? x.trip.minutes : null, m2: areaM2(d) }; });
  const best = (k, hi) => { const v = cols.map(c => c[k]).filter(v => v != null); return v.length > 1 ? (hi ? Math.max(...v) : Math.min(...v)) : null; };
  const b = { monthly: best("monthly"), dep: best("dep"), trip: best("trip"), m2: best("m2", true) };
  const cell = (c, k, html) => `<td class="${b[k] != null && c[k] === b[k] ? "best" : ""}">${html}</td>`;
  const row = (label, f) => `<tr><th>${esc(label)}</th>${cols.map(f).join("")}</tr>`;
  const table = `<table class="ctable"><thead><tr><th></th>${cols.map(c => `<td>${esc(c.d["동"])} ${esc(c.d["구조"])}<br><span style="color:var(--mute);font-weight:500">${esc(c.id)}</span></td>`).join("")}</tr></thead><tbody>
    ${row("매달", c => cell(c, "monthly", esc(money(c.monthly))))}
    ${row("보증금", c => cell(c, "dep", esc(money(c.dep))))}
    ${row(`${months}개월 합계`, c => cell(c, "monthly", esc(money(c.monthly * months))))}
    ${row("통학", c => cell(c, "trip", esc(c.x.trip ? c.x.trip.text : "-")))}
    ${row("면적", c => cell(c, "m2", esc(c.d["면적"])))}
    ${row("층", c => `<td>${esc(c.d["층"])}${c.d["반지하"] ? " · 반지하" : ""}${c.d["옥탑"] ? " · 옥탑" : ""}</td>`)}
    ${row("입주", c => `<td>${esc(c.d["입주"])}</td>`)}
    ${row("옵션", c => { const o = parseList(c.d["옵션"]); return `<td>${o.map(v => `<span class="opt">${esc(v)}</span>`).join("")}${need.filter(v => !o.includes(v)).map(v => `<span class="opt miss">${esc(v)}</span>`).join("")}</td>`; })}
    ${row("시세", c => `<td>${marketBadge(c.id)}</td>`)}
    ${row("주의", c => `<td>${cautionBadges(c.x, c.d).map(([k, t]) => `<span class="bd ${k}">${esc(t)}</span>`).join(" ") || "-"}</td>`)}
  </tbody></table>`;
  $("sh-body").innerHTML = table + `<details class="more"><summary>카톡으로 보낼 글 보기</summary><div class="preview" id="cmp-text">만들고 있어요…</div></details>`;
  try {
    const r = await tool("write_document", { kind: "방 비교", room_ids: ids, place: S.profile.place || undefined });
    $("cmp-text").innerHTML = linkify(r.display_text || "");
    if (r.ok !== false) $("sh-foot").insertAdjacentHTML("afterbegin", textFoot(() => r.message || r.display_text || ""));
  } catch (e) { $("cmp-text").textContent = "글을 만들지 못했어요."; }
}
async function openCard(id, keep) {
  S.active = id; drawRooms(); renderResults();
  const box = $("card"); box.hidden = false; if (!keep) box.innerHTML = '<div class="body loading">불러오는 중…</div>';
  let d; try { d = await detail(id); } catch (e) { box.innerHTML = '<div class="body">매물 정보를 불러오지 못했어요.</div>'; return; }
  if (S.active !== id) return;
  if (!d || !d.ok) { box.innerHTML = `<div class="body">${esc(id)} 매물을 찾지 못했어요.</div>`; return; }
  const x = S.results.find(r => r.room_id === id) || { room_id: id, cautions: [] };
  const opts = parseList(d["옵션"]), need = S.profile.options || [];
  const optHtml = opts.map(o => `<span class="opt">${esc(o)}</span>`).join("") + need.filter(o => !opts.includes(o)).map(o => `<span class="opt miss">${esc(o)}</span>`).join("");
  const fac = Object.entries(parseDict(d["주변시설_도보분"])).filter(([, v]) => v != null).map(([k, v]) => `${k} ${v}분`).join(" · ");
  const row = (k, v) => v ? `<div class="r"><div class="k">${esc(k)}</div><div>${v}</div></div>` : "";
  box.innerHTML = `<div class="photo">사진 준비 중</div><div class="body">
    <button class="x" aria-label="닫기">×</button>
    <h3>${esc(d["동"])} ${esc(d["구조"])}<small>${esc(id)}</small></h3>
    <div class="price">${esc(d["가격"])}</div>
    <div class="badges">${marketBadge(id)}${cautionBadges(x, d).map(([c, t]) => `<span class="bd ${c}">${esc(t)}</span>`).join("")}</div>
    <div class="rows">
      ${row("매달", esc(money(d["월_고정비_만원"])) + " <span style='color:var(--sub)'>(월세+관리비)</span>")}
      ${row("면적·층", esc(`${d["면적"]} · ${d["층"]}`))}
      ${row("입주", esc(d["입주"] + (d["입주_메모"] ? ` · ${d["입주_메모"]}` : "")))}
      ${row("관리비", esc((d["관리비_포함"] ? "포함: " + d["관리비_포함"] : "포함 항목 정보 없음") + (d["관리비_미포함"] ? " / 별도: " + d["관리비_미포함"] : "")))}
      ${row("옵션", optHtml)}
      ${row(S.place ? S.place.name.slice(0, 6) : "통학", x.trip ? esc(x.trip.text + (x.trip.source === "kakao" ? "" : " (추정)")) : "")}
      ${row("주변 도보", esc(fac))}
    </div>
    <div class="stack">
      <button class="btn" id="c-parent">부모님 점검사항</button>
      <div class="two"><button class="btn line" id="c-ask">중개사에게 문의</button><button class="btn line" id="c-cmp">${S.compare.includes(id) ? "비교함에서 빼기" : "비교함 담기"}</button></div>
      <button class="btn dark" id="c-go">이 방으로 진행 →</button>
    </div>
    <div class="note">${esc(d["데이터_기준일"] || "")} 기준 시연용 데이터 · <button class="linkbtn" id="c-share">카톡으로 방 공유</button></div>
  </div>`;
  box.querySelector(".x").onclick = () => { box.hidden = true; S.active = null; drawRooms(); renderResults(); };
  $("c-parent").onclick = () => parentSheet(id);
  $("c-ask").onclick = () => inquirySheet(id);
  $("c-cmp").onclick = () => toggleCompare(id);
  $("c-go").onclick = () => confirmRoom(id);
  $("c-share").onclick = () => kakaoShare(`[집핏] ${d["동"]} ${d["구조"]} (${id})\n${d["가격"]}\n${d["면적"]} · ${d["층"]}`, location.origin + `/app?ids=${id}`, "지도에서 보기");
  if (S.map) { const p = S.byId.get(id); if (p) S.map.panTo(new kakao.maps.LatLng(p.lat, p.lng)); }
  if (!S.market.has(id)) loadMarket(id);
}

/* ---------- 시트 ---------- */
function sheet({ title, sub, body, foot }) {
  $("sheet").innerHTML = `<div class="hd"><h3>${esc(title)}</h3>${sub ? `<p>${esc(sub)}</p>` : ""}<button class="x" aria-label="닫기">×</button></div>
    <div class="bd2" id="sh-body">${body}</div><div class="ft" id="sh-foot">${foot || ""}<button class="btn line sm" data-close>닫기</button></div>`;
  $("veil").hidden = false;
  $("sheet").querySelectorAll(".x,[data-close]").forEach(b => b.onclick = closeSheet);
}
function closeSheet() { $("veil").hidden = true; $("sheet").innerHTML = ""; }
$("veil").addEventListener("click", e => { if (e.target.id === "veil") closeSheet(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("veil").hidden) closeSheet(); });
function textFoot(getText, shareTitle) {
  setTimeout(() => {
    const c = $("sh-copy"), k = $("sh-kakao");
    if (c) c.onclick = async () => toast(await copy(getText()) ? "복사했어요." : "복사하지 못했어요.");
    if (k) k.onclick = () => kakaoShare(getText(), location.origin + "/v2", shareTitle || "집핏에서 보기");
  });
  return `<button class="btn sm line" id="sh-copy">복사</button><button class="btn sm kakao" id="sh-kakao">카톡으로 보내기</button>`;
}
async function docSheet(title, sub, args, render) {
  sheet({ title, sub, body: `<div class="loading">만들고 있어요…</div>` });
  try {
    const r = await tool("write_document", args);
    const text = r.message || r.display_text || "";
    $("sh-body").innerHTML = render ? render(r) : `<div class="preview">${linkify(r.display_text || "")}</div>`;
    $("sh-foot").insertAdjacentHTML("afterbegin", r.ok === false ? "" : textFoot(() => text));
  } catch (e) { $("sh-body").innerHTML = `<div class="empty">문서를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요.</div>`; }
}

/* 맞춤 중개사 문의: 그 방 데이터 + 학생 조건 + 시세에서 질문을 골라 이유와 함께 보여 준다 */
function inquiryQuestions(id, d) {
  const p = S.profile, qs = [], add = (score, q, why) => qs.push({ score, q, why, order: qs.length });
  const reg = d["등록일"], since = reg ? days(reg, today()) : null;
  if (since != null && since > 30) add(100, "아직 계약 가능한가요?", `등록한 지 ${since}일 지난 매물이에요`);
  else add(90, "지금도 계약 가능한가요?", "가장 먼저 확인할 것");
  const mi = String(d["입주"] || ""), miDate = (mi.match(/\d{4}-\d{2}-\d{2}/) || [])[0];
  if (p.moveIn && miDate && miDate > p.moveIn) add(85, `입주를 ${md(p.moveIn)}까지 당길 수 있을까요?`, `원하시는 입주일(${md(p.moveIn)})보다 입주 가능일(${md(miDate)})이 늦어요`);
  else if (d["입주_메모"]) add(70, "입주 가능한 날짜를 정확히 알려 주실 수 있나요?", "매물 정보의 입주일이 '확인 필요'예요");
  const opts = parseList(d["옵션"]);
  for (const o of (p.options || []).filter(o => !opts.includes(o))) add(80, `${o}를(을) 넣어 주실 수 있나요?`, "꼭 필요하다고 하신 옵션이 없어요");
  const m = S.market.get(id);
  if (m && m.verdict === "비싼 편") add(78, "주변 실거래보다 조금 높은 편인데, 가격 조정 여지가 있을까요?", "같은 동 비슷한 크기 실거래 중앙값보다 높아요");
  if (d["관리비_포함"] == null && !/관리비\s*\d/.test(String(d["가격"]))) add(75, "관리비는 매달 얼마이고, 무엇이 포함되나요?", "관리비 정보가 없어요");
  else if (/인터넷/.test(String(d["관리비_미포함"] || ""))) add(50, "인터넷은 따로 신청해야 하나요? 보통 월 얼마쯤 나오나요?", "관리비에 인터넷이 빠져 있어요");
  const dep = (S.byId.get(id) || {}).deposit || 0;
  if ((S.byId.get(id) || {}).deal === "전세" || dep >= 5000) add(74, "근저당이나 먼저 들어온 세입자 보증금이 있나요? 전세보증보험 가입이 되나요?", `보증금이 ${money(dep)}이라 계약 전에 꼭 확인해야 해요`);
  if (+p.months === 6) add(72, "6개월(한 학기) 계약이 가능한가요?", "학기 단위 계약을 원하셔서");
  if (d["반지하"]) add(62, "비 올 때 물이 들어오거나 곰팡이가 생긴 적이 있나요?", "반지하 매물이에요");
  if (d["옥탑"]) add(62, "여름·겨울 냉난방은 어떻게 하고, 단열 공사가 되어 있나요?", "옥탑방이에요");
  const m2 = areaM2(d); if (m2 && m2 < 14) add(55, "실제 전용면적이 몇 ㎡인가요?", "표시 면적이 최저주거기준(14㎡)보다 작아요");
  const fl = String(d["층"] || "").match(/^(\d+)층/); if (fl && +fl[1] >= 4) add(40, "엘리베이터가 있나요?", `${fl[1]}층이라 이사할 때 필요해요`);
  add(65, "계약 전에 등기부등본과 건축물대장을 볼 수 있을까요?", "계약 전 점검에 필요해요");
  add(30, "이번 주에 방을 볼 수 있을까요?", "방문 일정 잡기");
  return qs.sort((a, b) => b.score - a.score || a.order - b.order).map((x, i) => ({ ...x, on: i < 6 }));
}
async function inquirySheet(id) {
  const d = await detail(id);
  if (!S.market.has(id)) await Promise.race([loadMarket(id), new Promise(r => setTimeout(r, 3000))]);
  const qs = inquiryQuestions(id, d);
  const msg = () => `안녕하세요, 집핏에서 보고 문의드려요.\n[${id}] ${d["동"]} ${d["구조"]} · ${d["가격"]}\n` +
    qs.filter(q => q.on).map((q, i) => `${i + 1}. ${q.q}`).join("\n");
  sheet({ title: "중개사에게 문의", sub: "이 방과 입력하신 조건에 맞춰 고른 질문이에요. 빼거나 더할 수 있어요.",
    body: `${qs.map((q, i) => `<label class="q"><input type="checkbox" data-q="${i}" ${q.on ? "checked" : ""}><span>${esc(q.q)}<span class="why">${esc(q.why)}</span></span></label>`).join("")}
      <div class="preview" id="q-prev"></div>`,
    foot: textFoot(msg, "집핏에서 보기") });
  const upd = () => $("q-prev").textContent = msg();
  $("sheet").querySelectorAll("[data-q]").forEach(c => c.onchange = () => { qs[+c.dataset.q].on = c.checked; upd(); });
  upd();
}

/* 부모님 점검사항(확정 전): 돈 · 집 안전 · 생활 · 부모님이 하실 일 */
async function parentSheet(id) {
  const d = await detail(id), x = S.results.find(r => r.room_id === id) || {}, pin = S.byId.get(id) || {};
  const months = +S.profile.months || 12, mf = d["월_고정비_만원"], m2 = areaM2(d);
  const fac = parseDict(d["주변시설_도보분"]);
  const floorTxt = `${d["층"]}${d["반지하"] ? " · 반지하" : ""}${d["옥탑"] ? " · 옥탑" : ""}`;
  sheet({ title: "부모님 점검사항", sub: `${d["동"]} ${d["구조"]} (${id}) · 보증금을 보내기 전에 함께 보세요`,
    body: `
    <div class="grp"><h5>1. 돈</h5><div class="kv">
      <div class="k">보증금</div><div>${esc(money(pin.deposit))} <span style="color:var(--sub)">(계약이 끝나면 돌려받는 돈)</span></div>
      <div class="k">매달 나가는 돈</div><div>${esc(money(mf))} (월세+관리비)${d["관리비_미포함"] ? `<br><span style="color:var(--sub)">별도: ${esc(d["관리비_미포함"])}</span>` : ""}</div>
      <div class="k">${months}개월 합계</div><div>${esc(money(mf * months))} <span style="color:var(--sub)">(관리비에 빠진 공과금 제외)</span></div>
      <div class="k">주변 시세</div><div id="ps-market" class="loading">실거래가와 비교하는 중…</div>
    </div></div>
    <div class="grp"><h5>2. 집 안전</h5><div class="kv">
      <div class="k">층·구조</div><div>${esc(floorTxt)}</div>
      <div class="k">면적</div><div>${esc(d["면적"])}${m2 && m2 < 14 ? ` <span class="bd bad">최저주거기준(14㎡) 미만</span>` : ""}</div>
      <div class="k">건축물대장</div><div id="ps-building" class="loading">건축물대장을 조회하는 중… (20초쯤 걸려요)</div>
      <div class="k">보증금 보호</div><div id="ps-protect" class="loading">확인하는 중…</div>
      <div class="k">등기부</div><div><span class="bd warn">아직 확인 전</span> 계약 전에 소유자·근저당·압류를 꼭 확인해요</div>
    </div></div>
    <div class="grp"><h5>3. 생활</h5><div class="kv">
      <div class="k">통학</div><div>${x.trip ? esc(x.trip.text) + (S.place ? ` (${esc(S.place.name)})` : "") : "학교를 입력하면 보여요"}</div>
      <div class="k">가까운 곳</div><div>${esc(["지하철역", "버스정류장", "편의점", "약국", "대형마트"].filter(k => fac[k] != null).map(k => `${k} 도보 ${fac[k]}분`).join(" · ") || "정보 없음")}</div>
    </div></div>
    <div class="grp"><h5>4. 부모님이 하실 일</h5><ul>
      <li>보증금·계약금은 <b>등기부상 집주인 명의 계좌</b>로만 보내기</li>
      <li>계약하는 날 같이 가거나 영상통화로 집주인 신분증 확인하기</li>
      <li>등기부를 확인한 뒤에 송금하기(계약 진행 화면 ② 서류 확인에서 점검)</li>
    </ul></div>`,
    foot: textFoot(() => `[집핏] 부모님 점검사항\n${d["동"]} ${d["구조"]} (${id})\n${d["가격"]}\n매달 ${money(mf)}, ${months}개월 ${money(mf * months)}\n${floorTxt} · ${d["면적"]}\n등기부는 계약 전에 확인 예정`, "방 보기") });
  loadMarket(id).then(m => { const el = $("ps-market"); if (!el) return;
    el.className = ""; el.innerHTML = m && m.ok && m.verdict ? `<span class="bd ${m.verdict === "싼 편" ? "good" : m.verdict === "비싼 편" ? "bad" : "info"}">${esc(m.verdict)}</span> ${esc((m.display_text || "").split("\n")[0].replace(/^.*?(중앙값은)/, "$1"))}` : "비교할 실거래가 부족해요"; });
  tool("precheck_contract", { room_id: id }).then(r => {
    const b = r.building, el = $("ps-building"), pr = $("ps-protect"); if (!el) return;
    el.className = ""; el.textContent = b ? `${b.main_purpose || "?"}${b.etc_purpose ? `(${b.etc_purpose})` : ""}${b.families ? `, 가구 ${b.families}` : ""}${b.use_approval ? `, ${b.use_approval.slice(0, 4)}년 사용승인` : ""} · 매물 위치로 찾은 주소라 실제 주소와 다를 수 있어요` : "조회하지 못했어요. 계약할 주소를 받으면 다시 확인해요.";
    pr.className = ""; pr.textContent = (r.small_tenant && r.small_tenant.text) || "확인하지 못했어요.";
  }).catch(() => { const el = $("ps-building"); if (el) { el.className = ""; el.textContent = "조회하지 못했어요."; $("ps-protect").textContent = "확인하지 못했어요."; } });
}

function confirmRoom(id) {
  const d = S.details.get(id);
  sheet({ title: "이 방으로 진행할까요?", sub: "계약 진행 화면으로 바뀌어요. 언제든 다른 방으로 바꿀 수 있어요.",
    body: `<p>확정하면 방 보러 가기 → 서류 확인 → 계약 → 잔금·전입신고까지, 계약을 무사히 마칠 때까지 단계별로 할 일과 필요한 문서를 챙겨 드려요.</p>`,
    foot: `<button class="btn sm" id="cf-ok">${esc(id)}로 진행</button>` });
  $("cf-ok").onclick = async () => {
    const dd = await (d || detail(id)), pin = S.byId.get(id) || {}, x = S.results.find(r => r.room_id === id);
    S.confirmed = { id, title: `${dd["동"]} ${dd["구조"]}`, price: dd["가격"], monthly: dd["월_고정비_만원"], deposit: pin.deposit, rent: pin.rent, deal: pin.deal,
                    trip: x && x.trip ? x.trip.text : "", since: today() };
    S.step = 0; S.deal = { id }; if (!S.dates.moveIn && S.profile.moveIn) S.dates.moveIn = S.profile.moveIn;
    save(); closeSheet(); render();
  };
}

/* ---------- 2. 확정 후: 계약 진행 ---------- */
function stepDates() { return { contract: S.dates.contract, movein: S.dates.moveIn }; }
function checklist(stepKey, d) {
  const opts = parseList(d && d["옵션"]);
  const L = {
    visit: [
      ["수압과 온수: 세면대·샤워기를 동시에 틀어 보기", ""],
      ["벽 모서리·창틀·욕실 천장의 곰팡이와 누수 자국", d && d["반지하"] ? "반지하: 습기·하수 역류 흔적을 특히 확인" : ""],
      d && d["옥탑"] ? ["단열·결로 상태와 냉난방 방식", "옥탑방이에요"] : null,
      ...opts.filter(o => APPLIANCES.includes(o)).map(o => [`${o} 작동 확인`, "옵션 목록에 있는 것"]),
      opts.some(o => !APPLIANCES.includes(o)) ? [`${opts.filter(o => !APPLIANCES.includes(o)).join("·")} 상태 확인`, "옵션 목록에 있는 가구·설비"] : null,
      ["낮·밤 소음과 채광, 창문 방향", ""],
      ["휴대폰 신호, 현관 잠금장치", ""],
    ],
    docs: [["인터넷등기소에서 등기사항전부증명서 열람(700원)", "갑구: 소유자·압류 / 을구: 근저당"], ["정부24에서 건축물대장 열람(무료)", "용도·위반건축물 표시"],
           ["집주인 신분증과 등기부 소유자 대조", ""], ["중개사무소 등록 여부 확인", "국가공간정보포털 부동산중개업 조회"]],
    contract: [["집주인 신분증 이름·생년월일 = 등기부 소유자", ""], ["대리인이면 위임장 + 인감증명서 + 집주인과 통화", ""], ["계약서 주소(동·호수)가 등기부·건축물대장과 같은지", ""],
               ["금액·납부일·기간이 정확히 적혔는지", ""], ["특약이 그대로 들어갔는지, 양쪽 서명·날인", ""], ["중개대상물 확인·설명서와 공제증서 사본 받기", ""]],
    movein: [["잔금 당일 아침 등기부 다시 열람(새 근저당·압류 없는지)", "계약 날 이후 바뀐 게 없어야 송금해요"], ["등기부상 소유자 계좌로 송금, 영수증 받기", ""],
             ["열쇠·현관 비밀번호 받기", ""], ["전입신고 + 확정일자(정부24, 입주 당일)", "보증금 보호(대항력)는 다음 날 0시부터"],
             ["전월세 신고 대상이면 계약일부터 30일 안에 신고", "'일정 만들기'에서 대상인지 알려 줘요"]],
  };
  return (L[stepKey] || []).filter(Boolean).map(([t, why], i) => ({ key: `${S.confirmed.id}.${stepKey}.${i}`, t, why }));
}
async function renderProgress() {
  document.body.className = "progress-mode"; $("m1").className = ""; $("m2").className = "on";
  $("card").hidden = true; $("map").hidden = true; $("nomap").hidden = true; $("main").classList.add("tall");
  const c = S.confirmed, d = await detail(c.id), dates = stepDates();
  const ddays = { 2: dates.contract, 3: dates.movein };
  $("side").innerHTML = `
    <div class="pin"><div class="lbl">진행 중인 방</div><div class="t">${esc(c.title)} <span style="color:var(--mute);font-weight:500;font-size:12.5px">${esc(c.id)}</span></div>
      <div class="p">${esc(c.price)} · 매달 ${esc(money(c.monthly))}${c.trip ? " · " + esc(c.trip) : ""}</div>
      <button class="btn sm line" id="pg-back">다른 방 보기</button></div>
    <ol class="steps">${STEPS.map((s, i) => { const items = checklist(s.key, d), done = items.filter(x => S.checks[x.key]).length;
      const dd = ddays[i]; return `<li data-i="${i}" class="${i === S.step ? "on" : ""} ${items.length && done === items.length ? "done" : ""}">
        <span class="n">${items.length && done === items.length ? "✓" : i + 1}</span><span class="nm">${esc(s.name)}<span class="sub">${esc(s.sub)} · ${done}/${items.length}</span></span>
        <span class="dday ${dd && days(today(), dd) < 0 ? "past" : ""}">${dd ? esc(ddayText(dd)) : ""}</span></li>`; }).join("")}</ol>`;
  $("side").querySelectorAll(".steps li").forEach(li => li.onclick = async () => { S.step = +li.dataset.i; save(); await renderProgress();
    if (window.innerWidth < 900) $("progress").scrollIntoView({ behavior: "smooth" }); });
  $("pg-back").onclick = () => {
    sheet({ title: "다른 방을 볼까요?", sub: "체크한 내용은 이 브라우저에 남아요.", body: `<p>탐색 화면으로 돌아가면 이 방의 확정이 풀려요.</p>`,
            foot: `<button class="btn sm" id="bk-ok">탐색으로 돌아가기</button>` });
    $("bk-ok").onclick = () => { S.confirmed = null; save(); closeSheet(); render(); };
  };
  const pg = $("progress"); pg.hidden = false;
  pg.innerHTML = `<div class="panel">${stepPanel(S.step, d)}</div>`;
  pg.querySelectorAll("[data-ck]").forEach(cb => cb.onchange = () => { S.checks[cb.dataset.ck] = cb.checked; save(); cb.closest(".todo").classList.toggle("done", cb.checked); refreshStepCounts(d); showFinish(d); });
  showFinish(d);
  pg.querySelectorAll("[data-act]").forEach(b => b.onclick = () => ACTIONS[b.dataset.act](d));
  pg.querySelectorAll("[data-date]").forEach(inp => inp.onchange = () => { S.dates[inp.dataset.date] = inp.value; save(); renderProgress(); });
  pg.querySelectorAll("[data-f]").forEach(el => el.onchange = () => { setPath(el.dataset.f, readField(el)); save();
    if (el.dataset.type === "check") el.closest(".todo").classList.toggle("done", el.checked); });
  bindResult(d);
  const nx = $("pg-next"); if (nx) nx.onclick = () => { S.step = Math.min(STEPS.length - 1, S.step + 1); save(); renderProgress(); $("progress").scrollTop = 0; };
}
function allDone(d) { return STEPS.every(s => checklist(s.key, d).every(x => S.checks[x.key])); }
function showFinish(d) {
  const items = checklist(STEPS[S.step].key, d), cnt = $("progress").querySelector(".cnt");
  if (cnt) cnt.textContent = `${items.filter(x => S.checks[x.key]).length}/${items.length}`;
  const f = $("finish"); if (f) f.hidden = !allDone(d);
}
function refreshStepCounts(d) {
  $("side").querySelectorAll(".steps li").forEach(li => { const s = STEPS[+li.dataset.i], items = checklist(s.key, d), done = items.filter(x => S.checks[x.key]).length;
    li.querySelector(".sub").textContent = `${s.sub} · ${done}/${items.length}`; const all = items.length && done === items.length;
    li.classList.toggle("done", !!all); li.querySelector(".n").textContent = all ? "✓" : +li.dataset.i + 1; });
}
function todos(items) {
  return items.map(x => `<label class="todo ${S.checks[x.key] ? "done" : ""}"><input type="checkbox" data-ck="${esc(x.key)}" ${S.checks[x.key] ? "checked" : ""}>
    <span><span class="what">${esc(x.t)}</span>${x.why ? `<span class="why">${esc(x.why)}</span>` : ""}</span></label>`).join("");
}
function act(key, title, sub) { return `<button class="act" data-act="${key}"><b>${esc(title)}</b><span>${esc(sub)}</span></button>`; }
/* 입력 칸: data-f="경로"로 S.deal에 바로 저장한다 */
function getPath(path) { return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), S.deal); }
function setPath(path, v) { const ks = path.split("."), last = ks.pop(); let o = S.deal; for (const k of ks) o = o[k] = o[k] || {}; if (v === null || v === "") delete o[last]; else o[last] = v; }
function fTri(path, label) { const v = getPath(path);
  return `<label class="f">${esc(label)}<select data-f="${path}" data-type="tri"><option value="">모름</option><option value="true" ${v === true ? "selected" : ""}>있음·예</option><option value="false" ${v === false ? "selected" : ""}>없음·아니오</option></select></label>`; }
function fNum(path, label, ph, dflt) { const v = getPath(path) ?? dflt ?? "";
  return `<label class="f">${esc(label)}<input type="number" inputmode="numeric" data-f="${path}" data-type="num" value="${esc(v)}" placeholder="${esc(ph || "")}"></label>`; }
function fText(path, label, ph, dflt, wide) { const v = getPath(path) ?? dflt ?? "";
  return `<label class="f" ${wide ? 'style="grid-column:1/-1"' : ""}>${esc(label)}<input data-f="${path}" value="${esc(v)}" placeholder="${esc(ph || "")}"></label>`; }
function fDate(path, label, dflt) { const v = getPath(path) ?? dflt ?? "";
  return `<label class="f">${esc(label)}<input type="date" data-f="${path}" value="${esc(v)}"></label>`; }
function fCheck(path, label, why) {
  return `<label class="todo ${getPath(path) === true ? "done" : ""}"><input type="checkbox" data-f="${path}" data-type="check" ${getPath(path) === true ? "checked" : ""}><span><span class="what">${esc(label)}</span>${why ? `<span class="why">${esc(why)}</span>` : ""}</span></label>`; }
function readField(el) {
  const t = el.dataset.type;
  if (t === "check") return el.checked ? true : null;
  if (t === "tri") return el.value === "true" ? true : el.value === "false" ? false : null;
  if (t === "num") return el.value === "" ? null : Number(el.value);
  return el.value.trim();
}
async function post(body) {
  const r = await fetch("/api/v2/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json(); if (!r.ok || d.ok === false) throw new Error(d.error || "실패"); return d;
}
const LV = { "안전": "good", "확인 필요": "warn", "위험": "bad", "맞음": "good", "다름": "bad", "빠짐": "warn", "주의": "warn" };
const vcls = v => (v === "확인 필요" ? "확인" : v);
function stepPanel(i, d) {
  const s = STEPS[i], items = checklist(s.key, d), done = items.filter(x => S.checks[x.key]).length, c = S.confirmed;
  const head = `<div class="eyebrow">${i + 1}단계 / ${STEPS.length}</div><h2>${esc(s.name)}</h2>`;
  const list = `<div class="box"><h4>할 일 <span class="cnt">${done}/${items.length}</span></h4>${todos(items)}</div>`;
  const next = i < STEPS.length - 1 ? `<button class="btn" id="pg-next">다음 단계: ${esc(STEPS[i + 1].name)} →</button>` : "";
  const P = {
    0: `${head}<p class="desc">이 방의 특성(${esc([d["층"], d["반지하"] ? "반지하" : "", d["옥탑"] ? "옥탑" : ""].filter(Boolean).join(" · "))})에 맞춘 현장 체크리스트예요.</p>
        <div class="box"><h4>도움</h4><div class="actions">${act("inquiry", "중개사에게 문의", "방문 전에 물어볼 것")}${act("parent", "부모님 점검사항", "방 보러 가기 전에 공유")}</div></div>
        <div class="box"><h4>계약할 집 주소</h4><p class="hint">방을 볼 때 중개사에게 동·호수까지 받아 적어 두세요. 건축물대장 조회와 계약서 대조에 써요.</p>
          <div class="inline">${fText("address", "주소(동·호수까지)", "예: 서울 마포구 노고산동 31-12 302호", "", true)}</div></div>${list}${next}`,
    1: `${head}<p class="desc">인터넷등기소에서 등기부를 열람(700원)해 옆에 두고, 적힌 대로 골라 넣으세요. 판정은 정해진 규칙으로 해서 같은 값이면 늘 같은 결과가 나와요.</p>
        <div class="box"><h4>등기부 갑구 <span class="cnt">소유권·집주인</span></h4><div class="inline">
          ${fText("ownerName", "소유자 이름", "계약서 대조에만 써요", "")}${fTri("reg.owner_matches_landlord", "계약할 사람 = 소유자")}
          ${fTri("reg.seizure_or_auction", "압류·가압류·경매")}${fTri("reg.trust_registered", "신탁")}${fTri("reg.injunction", "가처분")}
          ${fTri("reg.provisional", "가등기")}${fTri("reg.lease_registration", "임차권등기")}</div></div>
        <div class="box"><h4>등기부 을구 <span class="cnt">담보와 보증금</span></h4><div class="inline">
          ${fNum("reg.mortgage_max_claim_manwon", "근저당 채권최고액 합계(만원)", "없으면 0")}${fDate("reg.mortgage_set_date", "가장 먼저 잡힌 근저당 날짜")}
          ${fNum("reg.senior_deposits_manwon", "먼저 들어온 세입자 보증금(만원)", "다가구일 때")}${fNum("reg.estimated_value_manwon", "집 시세(만원, 선택)", "모르면 비움")}</div></div>
        <div class="box"><h4>등기부에 없는 것</h4><p class="hint">등기부만 봐서는 알 수 없어 따로 받아야 해요. 집주인은 계약 때 납세증명서와 확정일자 부여현황을 보여 줄 의무가 있어요(주택임대차보호법 제3조의7).</p>
          ${fCheck("reg.id_checked", "집주인 신분증을 보고 소유자와 같은 사람인지 확인했어요")}${fCheck("reg.tax_arrears_checked", "국세·지방세 납세증명서를 받았어요")}
          ${fCheck("reg.fixed_date_info", "확정일자 부여현황(먼저 들어온 세입자 보증금)을 받았어요")}${fCheck("reg.broker_checked", "중개사무소 등록을 확인했어요", "국가공간정보포털 부동산중개업 조회")}
          <div class="inline" style="margin-top:10px">${fTri("reg.illegal_building", "건축물대장 위반건축물 표시")}</div>
          <button class="btn" data-act="regcheck">점검하기</button><span class="hint" style="margin-left:10px">${S.deal.address ? "건축물대장도 같이 조회해요(20초쯤)" : "①에 주소를 넣으면 그 주소로 건축물대장을 조회해요"}</span>
          <div id="reg-result">${S.deal.regResult ? regView(S.deal.regResult) : ""}</div></div>
        <div class="box"><h4>문서</h4><div class="actions">${act("docreq", "서류 요청 문자", "등기부·건축물대장 등 이 방에 필요한 서류만")}</div></div>${list}${next}`,
    2: `${head}<p class="desc">계약 전에 특약을 정하고, 계약서를 쓴 뒤에는 적힌 내용이 등기부·특약과 맞는지 대조해요.</p>
        <div class="box"><h4>계약일</h4><div class="inline"><label class="f">계약서 쓰는 날<input type="date" data-date="contract" value="${esc(S.dates.contract)}"></label></div></div>
        <div class="box"><h4>계약 전 준비</h4><div class="actions">${act("price", "가격 조정 문자", "실거래 시세를 근거로")}${act("terms", "특약 만들기", "필수 / 권장 / 상황별")}</div></div>
        <div class="box"><h4>계약서 대조</h4><p class="hint">계약서에 적힌 그대로 넣으세요. 등기부 소유자(${esc(S.deal.ownerName || "②에서 입력")})·주소(${esc(S.deal.address || "①에서 입력")})와 비교해요. 계좌번호는 넣지 마세요.</p>
          <div class="inline">${fText("contract.landlord_name", "계약서 임대인 이름", "", "")}${fText("contract.account_holder", "송금 계좌 예금주", "이름만", "")}
            ${fText("contract.contract_address", "계약서 주소(동·호수까지)", "", S.deal.address || "", true)}
            ${fNum("contract.deposit_manwon", "보증금(만원)", "", c.deposit)}${fNum("contract.down_payment_manwon", "계약금(만원)", "", "")}
            ${fNum("contract.middle_payment_manwon", "중도금(만원)", "없으면 비움", "")}${fNum("contract.balance_manwon", "잔금(만원)", "", "")}
            ${c.deal === "전세" ? "" : fNum("contract.monthly_rent_manwon", "월세(만원)", "", c.rent)}${fDate("contract.balance_date", "잔금일", S.dates.moveIn || "")}</div>
          ${fCheck("contract.agent_contract", "집주인 대신 대리인과 계약해요")}
          <label class="f" style="margin-top:10px">계약서 특약(한 줄에 하나)<textarea data-f="contract.terms_text" placeholder="계약서 특약란에 적힌 문장을 그대로 넣으세요">${esc(getPath("contract.terms_text") || "")}</textarea></label>
          <div class="row-btns"><button class="btn line sm" data-act="pasteterms">추천 특약 붙여 넣기</button><button class="btn" data-act="contractcheck">대조하기</button></div>
          <div id="ct-result">${S.deal.contractResult ? contractView(S.deal.contractResult) : ""}</div></div>
        <div class="box"><h4>문서</h4><div class="actions">${act("summary", "계약 한 장 요약", "보관·부모님 공유용")}</div></div>${list}${next}`,
    3: `${head}<p class="desc">계약의 마지막 단계예요. 송금 전에 등기부를 한 번 더 보고, 입주 당일 전입신고와 확정일자를 받으면 보증금이 보호돼요.</p>
        <div class="box"><h4>날짜</h4><div class="inline"><label class="f">잔금·입주일<input type="date" data-date="moveIn" value="${esc(S.dates.moveIn)}"></label></div></div>
        <div class="box"><h4>잔금 날 등기부 재점검</h4><p class="hint">잔금을 보내기 전, 오늘 다시 연 등기부를 보고 골라 주세요. ② 서류 확인 때와 비교해요.</p>
          <div class="inline">${fTri("recheck.owner_same", "소유자가 그대로예요")}${fTri("recheck.seizure_or_auction", "압류·가압류·경매")}${fTri("recheck.trust_registered", "신탁")}
            ${fTri("recheck.injunction", "가처분")}${fTri("recheck.provisional", "가등기")}${fTri("recheck.lease_registration", "임차권등기")}
            ${fNum("recheck.mortgage_max_claim_manwon", "근저당 채권최고액 합계(만원)", "없으면 0")}</div>
          <button class="btn" data-act="recheck">비교하기</button><div id="rc-result">${S.deal.recheckResult ? recheckView(S.deal.recheckResult) : ""}</div></div>
        <div class="box"><h4>문서</h4><div class="actions">${act("plan", "일정 만들기", "잔금·전입신고·전월세 신고 마감")}${act("summary", "계약 한 장 요약", "부모님께 보내고 보관하기")}</div></div>${list}
        <div class="box" id="finish" hidden><h4>계약을 무사히 마쳤어요</h4><p style="margin:0 0 10px">잔금 송금, 전입신고와 확정일자까지 끝났어요. 계약서·영수증·확정일자 받은 계약서는 사진으로도 남겨 두세요.</p>
          <button class="btn kakao" data-act="donecard">부모님께 완료 알리기</button></div>`,
  };
  return P[i];
}
function regView(r) {
  return `<div class="result"><div><span class="verdict ${esc(vcls(r.verdict))}">${esc(r.verdict)}</span> <b>${esc(r.conclusion || "")}</b></div>
    ${(r.bundles || []).map(b => `<div class="bundle"><div class="bh"><b>${esc(b.name)}</b><span class="bd ${LV[b.level]}">${esc(b.level)}</span></div>
      ${b.items.map(x => `<div class="finding"><span class="lvl ${esc(vcls(x.level))}">${esc(x.level)}</span><b>${esc(x.item)}</b> ${esc(x.text)}<span class="code">${esc(x.code)}</span>
        ${x.next ? `<div class="nexta">→ ${esc(x.next)}</div>` : ""}</div>`).join("")}</div>`).join("")}
    <div class="note">보증금 보호: ${esc(r.protect || "")}</div>
    ${r.building ? `<div class="note">건축물대장: ${esc([r.building.main_purpose, r.building.etc_purpose, r.building.use_approval ? r.building.use_approval.slice(0, 4) + "년 사용승인" : ""].filter(Boolean).join(" · "))}</div>` : ""}
    <div class="row-btns">${r.parent_link ? `<button class="btn kakao sm" data-act="sendcard">부모님께 확인 카드 보내기</button>` : ""}<button class="btn line sm" data-copy="reg">결과 복사</button></div></div>`;
}
function contractView(r) {
  return `<div class="result"><div><span class="verdict ${esc(vcls(r.verdict))}">${esc(r.verdict)}</span> <b>${esc((r.display_text || "").split("\n")[0].replace(/^계약서 대조: \S+( 필요)? — /, ""))}</b></div>
    ${(r.items || []).map(x => `<div class="finding"><span class="bd ${LV[x.status] || ""}">${esc(x.status)}</span> <b>${esc(x.item)}</b> ${esc(x.text)}</div>`).join("")}
    ${r.fix_message ? `<div class="preview">${esc(r.fix_message)}</div><div class="row-btns"><button class="btn line sm" data-copy="fix">수정 요청 복사</button><button class="btn kakao sm" data-act="sendfix">카톡으로 보내기</button></div>` : ""}</div>`;
}
function recheckView(r) {
  return `<div class="result"><div><span class="verdict ${esc(vcls(r.verdict))}">${esc(r.verdict)}</span> <b>${esc(r.headline)}</b></div>
    ${(r.changes || []).map(x => `<div class="finding"><span class="lvl 위험">위험</span><b>${esc(x.item)}</b> ${esc(x.text)}</div>`).join("")}</div>`;
}
function bindResult(d) {
  $("progress").querySelectorAll("#reg-result [data-act], #ct-result [data-act], #rc-result [data-act]").forEach(b => b.onclick = () => ACTIONS[b.dataset.act](d));
  $("progress").querySelectorAll("[data-copy]").forEach(b => b.onclick = async () => {
    const t = b.dataset.copy === "reg" ? S.deal.regResult.display_text : S.deal.contractResult.fix_message;
    toast(await copy(t) ? "복사했어요." : "복사하지 못했어요."); });
}
const ACTIONS = {
  inquiry: d => inquirySheet(S.confirmed.id),
  parent: d => parentSheet(S.confirmed.id),
  async regcheck(d) {
    const c = S.confirmed, box = $("reg-result");
    box.innerHTML = `<div class="loading" style="margin-top:12px">점검하고 있어요… 건축물대장 조회까지 20초쯤 걸려요.</div>`;
    try {
      const r = await post({ kind: "registry", room_id: c.id, address: S.deal.address || undefined, ...(S.deal.reg || {}) });
      S.deal.regResult = r; save(); box.innerHTML = regView(r); bindResult(d);
    } catch (e) { box.innerHTML = `<div class="empty">점검하지 못했어요. 잠시 뒤 다시 눌러 주세요.</div>`; }
  },
  sendcard() { const r = S.deal.regResult; if (r && r.parent_link) kakaoShare(r.parent_share_text || "[집핏] 자취방 계약 전 점검 — 부모님 확인용", r.parent_link, "확인 카드 보기"); },
  docreq: () => docSheet("서류 요청 문자", "계약 전에 중개사·집주인에게 보낼 문자예요.", { kind: "서류 요청", room_ids: [S.confirmed.id] }),
  pasteterms() {
    if (!(S.deal.terms || []).length) return toast("'특약 만들기'를 먼저 눌러 주세요.");
    const ta = $("progress").querySelector('[data-f="contract.terms_text"]'); ta.value = S.deal.terms.join("\n"); setPath("contract.terms_text", ta.value); save();
  },
  async contractcheck(d) {
    const c = S.confirmed, k = S.deal.contract || {}, box = $("ct-result");
    box.innerHTML = `<div class="loading" style="margin-top:12px">대조하고 있어요…</div>`;
    const pick = (key, dflt) => (k[key] ?? dflt ?? undefined);
    try {
      const r = await post({ kind: "contract", room_id: c.id, owner_name: S.deal.ownerName, landlord_name: k.landlord_name, agent_contract: k.agent_contract === true,
        registry_address: S.deal.address, contract_address: pick("contract_address", S.deal.address), deposit_manwon: pick("deposit_manwon", c.deposit),
        down_payment_manwon: k.down_payment_manwon, middle_payment_manwon: k.middle_payment_manwon, balance_manwon: k.balance_manwon,
        monthly_rent_manwon: c.deal === "전세" ? 0 : pick("monthly_rent_manwon", c.rent), contract_date: S.dates.contract || undefined,
        balance_date: pick("balance_date", S.dates.moveIn || undefined), move_in_date: S.dates.moveIn || undefined,
        special_terms: (k.terms_text || "").split("\n").map(x => x.trim()).filter(Boolean), account_holder: k.account_holder,
        has_mortgage: ((S.deal.reg || {}).mortgage_max_claim_manwon || 0) > 0, parent_pays: true });
      S.deal.contractResult = r; save(); box.innerHTML = contractView(r); bindResult(d);
    } catch (e) { box.innerHTML = `<div class="empty">대조하지 못했어요.</div>`; }
  },
  sendfix() { const r = S.deal.contractResult; if (r && r.fix_message) kakaoShare(r.fix_message, location.origin + "/v2", "집핏에서 보기"); },
  async recheck(d) {
    const box = $("rc-result");
    if (!S.deal.regResult) { toast("② 서류 확인에서 먼저 점검해 주세요."); return; }
    box.innerHTML = `<div class="loading" style="margin-top:12px">비교하고 있어요…</div>`;
    try { const r = await post({ kind: "recheck", before: S.deal.reg || {}, after: S.deal.recheck || {} });
          S.deal.recheckResult = r; save(); box.innerHTML = recheckView(r); }
    catch (e) { box.innerHTML = `<div class="empty">비교하지 못했어요.</div>`; }
  },
  donecard() { const c = S.confirmed;
    kakaoShare(`[집핏] 자취방 계약을 무사히 마쳤어요\n${c.title} (${c.id})\n${c.price}\n잔금 송금, 전입신고·확정일자 완료${S.dates.moveIn ? `\n입주일 ${S.dates.moveIn}` : ""}`, location.origin + "/v2", "집핏에서 보기"); },
  price: () => {
    const c = S.confirmed;
    sheet({ title: "가격 조정 문자", sub: "원하는 금액을 넣으면 실거래 시세를 근거로 문자를 써 드려요.",
      body: `<div class="inline"><label class="f">원하는 보증금(만원)<input type="number" id="pr-dep" value="${esc(c.deposit ?? "")}"></label>
        ${c.deal === "전세" ? "" : `<label class="f">원하는 월세(만원)<input type="number" id="pr-rent" value="${esc(c.rent != null ? Math.max(0, c.rent - 3) : "")}"></label>`}</div>
        <button class="btn sm" id="pr-go">문자 만들기</button><div id="pr-out"></div>` });
    $("pr-go").onclick = async () => { $("pr-out").innerHTML = `<div class="loading" style="margin-top:10px">시세와 비교하는 중…</div>`;
      const args = { kind: "가격 조정", room_ids: [c.id], desired_deposit_manwon: Number($("pr-dep").value) || undefined };
      if ($("pr-rent")) args.desired_rent_manwon = Number($("pr-rent").value) || undefined;
      try { const r = await tool("write_document", args); $("pr-out").innerHTML = `<div class="preview">${linkify(r.display_text || "")}</div>`;
            if (r.message) $("sh-foot").insertAdjacentHTML("afterbegin", textFoot(() => r.message)); }
      catch (e) { $("pr-out").innerHTML = `<div class="empty">만들지 못했어요.</div>`; } };
  },
  async terms() {
    const c = S.confirmed, hasMortgage = ((S.deal.reg || {}).mortgage_max_claim_manwon || 0) > 0;
    sheet({ title: "특약", sub: "필수는 꼭, 권장은 가능하면, 상황별은 해당될 때 넣어요. ○○는 실제 내용으로 바꿔 주세요.", body: `<div class="loading">만들고 있어요…</div>` });
    try {
      const r = await tool("draft_special_terms", { room_id: c.id, has_mortgage: hasMortgage, early_leave_possible: true, contract_months: +S.profile.months || 12,
        move_in_date: S.dates.moveIn || undefined, parent_pays_deposit: true });
      const MUST = ["권리 설정 금지", "체납 세금", "보증금 반환", "근저당 처리"], REC = ["옵션 수리", "입주 상태 기록", "관리비", "송금 계좌"];
      const grp = { 필수: [], 권장: [], 상황별: [] };
      for (const t of r.terms || []) (MUST.includes(t.tag) ? grp.필수 : REC.includes(t.tag) ? grp.권장 : grp.상황별).push(t);
      const all = Object.values(grp).flat();
      S.deal.terms = all.map(t => t.text); save();
      $("sh-body").innerHTML = Object.entries(grp).filter(([, v]) => v.length).map(([k, v]) => `<div class="grp"><h5><span class="bd ${k === "필수" ? "bad" : k === "권장" ? "info" : ""}">${k}</span></h5>
        ${v.map(t => `<div class="term"><b>${esc(t.tag)}</b>${esc(t.text)}</div>`).join("")}</div>`).join("");
      $("sh-foot").insertAdjacentHTML("afterbegin", textFoot(() => all.map((t, i) => `${i + 1}. ${t.text}`).join("\n")));
    } catch (e) { $("sh-body").innerHTML = `<div class="empty">특약을 만들지 못했어요.</div>`; }
  },
  summary: () => docSheet("계약 한 장 요약", "보관하고 부모님과 공유하는 요약이에요. 계좌번호는 넣지 않아요.",
    { kind: "계약 요약", room_ids: [S.confirmed.id], move_in_date: S.dates.moveIn || undefined, contract_date: S.dates.contract || undefined, contract_months: +S.profile.months || 12 }),
  async plan() {
    const c = S.confirmed;
    if (!S.dates.moveIn) return toast("입주일을 먼저 넣어 주세요.");
    sheet({ title: "계약 마무리 일정", sub: "잔금부터 신고까지, 캘린더에 하나씩 넣을 수 있어요.", body: `<div class="loading">만들고 있어요…</div>` });
    try {
      const r = await tool("plan_after_contract", { move_in_date: S.dates.moveIn, contract_months: +S.profile.months || 12, contract_date: S.dates.contract || undefined,
        deposit_manwon: c.deposit || 0, monthly_rent_manwon: c.rent || 0, include_subsidy_check: false });
      const KEEP = ["잔금 날", "입주: 전입신고 + 확정일자", "전월세 신고 마감"];   // 계약을 마치는 데 필요한 일정만
      $("sh-body").innerHTML = (r.events || []).filter(e => KEEP.includes(e.title)).map(e => `<div class="ev"><span class="d">${esc(e.date)}</span><span>${esc(e.title)}<small>${esc(e.detail)}</small></span>
        ${e.gcal_link ? `<a href="${esc(e.gcal_link)}" target="_blank" rel="noopener">캘린더에 넣기</a>` : ""}</div>`).join("") +
        (r.warnings || []).map(w => `<div class="note">※ ${esc(w)}</div>`).join("");
    } catch (e) { $("sh-body").innerHTML = `<div class="empty">일정을 만들지 못했어요.</div>`; }
  },
};

/* ---------- 시작 ---------- */
function render() { window.scrollTo(0, 0); if (S.confirmed) renderProgress(); else renderExplore(); }
(async () => {
  load();
  try { S.pins = (await (await fetch("/api/rooms")).json()).pins || []; } catch (e) {}
  S.byId = new Map(S.pins.map(p => [p.id, p]));
  if (S.confirmed && !S.byId.has(S.confirmed.id)) S.confirmed = null;
  S.step = Math.max(0, Math.min(STEPS.length - 1, +S.step || 0));
  if (!S.deal || (S.confirmed && S.deal.id !== S.confirmed.id)) S.deal = { id: S.confirmed ? S.confirmed.id : null };
  render();
  loadKakao();
})();
</script>
</body>
</html>
"""
