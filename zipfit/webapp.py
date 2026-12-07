"""집핏 웹 (/app): 지도 + 매물 카드 + 채팅 화면과 매물 API(/api/rooms).

- /app?lat=&lng=&r=&ids=&place= : search_rooms의 '지도에서 보기' 링크 형식. ids 매물을 1, 2, 3… 번호 핀으로,
  나머지 매물은 회색 점으로, place 위치와 반경 r(m)을 원으로 표시한다.
- 오른쪽 채팅은 LLM 없이 집핏 MCP 도구(/mcp)를 바로 부르는 간단 모드다(같은 입력 → 같은 결과).
  "연세대 근처 월 60 이하", "L021 가격 괜찮아?", "L021 계약 전 점검", "L021 특약" 같은 문장을 알아듣는다.
- 지도·카톡 공유는 카카오 JavaScript 키(KAKAO_JS_KEY). 카카오 디벨로퍼스 > 플랫폼 > Web에 이 사이트 도메인 등록 필요.
  키가 없으면 지도 대신 안내 문구, 공유는 링크 복사로 대신한다.
- /api/rooms           → {"pins": [{id, lat, lng, deal, deposit, rent, dong, ...}]}
  /api/rooms?ids=L001,… → {"rooms": [매물 원본 객체]}  (한 번에 최대 50개)
"""
from __future__ import annotations

import json
import os
from typing import Any, Iterable

from .places import ALIASES, GAZETTEER
from .rooms import Room

MAX_IDS = 50
KAKAO_SDK_VERSION = "2.8.5"


def js_key() -> str:
    return os.environ.get("KAKAO_JS_KEY", "").strip()


def pin(r: Room) -> dict[str, Any]:
    return {"id": r.id, "lat": r.lat, "lng": r.lng, "deal": r.deal, "deposit": r.deposit, "rent": r.rent,
            "dong": r.dong, "maint": r.maint, "monthly_fixed": r.monthly_fixed, "structure": r.structure,
            "pyeong": r.pyeong, "floor": r.floor_text, "move_in": r.move_in_text, "semi_basement": r.semi_basement,
            "rooftop": r.rooftop}


def api_rooms(rooms: list[Room], ids_param: str | None) -> dict[str, Any]:
    if ids_param:
        want = [i.strip().upper() for i in ids_param.split(",") if i.strip()][:MAX_IDS]
        by_id = {r.id.upper(): r for r in rooms}
        return {"rooms": [{"ok": True, **by_id[i].raw} if i in by_id else {"ok": False, "매물ID": i} for i in want]}
    return {"pins": [pin(r) for r in rooms]}


def place_names(dongs: Iterable[str] = ()) -> list[str]:
    """채팅 문장에서 찾을 장소 이름(학교·역 사전, 줄임말, 매물이 있는 동). 긴 이름부터."""
    names = set(GAZETTEER) | set(ALIASES) | {d for d in dongs if d}
    return sorted(names, key=lambda s: (-len(s), s))


def category_words() -> list[str]:
    """'헬스장 가까운 방'처럼 시설 종류로 물을 때 알아볼 말(두 글자 이상, 긴 말부터). 학교·역 이름이 있으면 그쪽이 먼저."""
    from .nearby import ALIASES as CATEGORY_ALIASES
    return sorted((w for w in CATEGORY_ALIASES if len(w) >= 2), key=lambda s: (-len(s), s))


def app_html(dongs: Iterable[str] = ()) -> str:
    cfg = {"kakaoKey": js_key(), "sdk": KAKAO_SDK_VERSION, "places": place_names(dongs), "categories": category_words()}
    return APP_HTML.replace("__CONFIG__", json.dumps(cfg, ensure_ascii=False).replace("<", "\\u003c"))  # <script> 안에서 안전하게


APP_HTML = r"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 ZipFit · 신촌·홍대 자취방</title>
<style>
  :root { --ink:#1b1f2a; --sub:#5f6577; --line:#e4e7ef; --bg:#f6f7fb; --accent:#3b5bfd; --accent-weak:#eef1ff; --kakao:#fee500; }
  * { box-sizing:border-box; }
  html, body { height:100%; margin:0; }
  body { font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; color:var(--ink);
         background:#fff; line-height:1.5; display:flex; flex-direction:column; }
  header { display:flex; align-items:baseline; gap:10px; padding:12px 18px; border-bottom:1px solid var(--line); flex:none; }
  header h1 { margin:0; font-size:20px; letter-spacing:-0.02em; } header h1 a { color:var(--accent); text-decoration:none; }
  header p { margin:0; font-size:13px; color:var(--sub); }
  .layout { flex:1; display:grid; grid-template-columns:minmax(0,1fr) 420px; min-height:0; }
  .mapwrap { position:relative; min-height:0; background:#e9ecf3; }
  #map { width:100%; height:100%; }
  .nomap { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; text-align:center; padding:24px 24px 24px 380px;
           color:var(--sub); font-size:14px; }
  /* 지도 표시 */
  .dot { width:10px; height:10px; border-radius:50%; background:#8d93a5; border:1.5px solid #fff; opacity:.85; cursor:pointer; box-shadow:0 0 2px rgba(0,0,0,.35); }
  .dot.active { background:var(--accent); width:14px; height:14px; opacity:1; }
  .num { width:30px; height:30px; border-radius:50% 50% 50% 0; transform:rotate(-45deg); background:var(--accent); border:2px solid #fff;
         box-shadow:0 2px 6px rgba(0,0,0,.3); cursor:pointer; display:flex; align-items:center; justify-content:center; }
  .num span { transform:rotate(45deg); color:#fff; font-weight:800; font-size:14px; }
  .num.active { background:#1f3bd6; width:36px; height:36px; }
  .placelabel { background:#1b1f2a; color:#fff; border-radius:6px; padding:3px 9px; font-size:12px; font-weight:700; white-space:nowrap; }
  /* 매물 카드 */
  .card { position:absolute; left:14px; top:14px; width:340px; max-height:calc(100% - 28px); overflow-y:auto; background:#fff; border-radius:16px;
          box-shadow:0 8px 28px rgba(0,0,0,.16); z-index:20; font-size:14px; }
  .card[hidden] { display:none; }
  .photo { height:150px; background:linear-gradient(135deg,#e7e3fb,#e3e9fd); display:flex; align-items:center; justify-content:center; color:#8a8fb0; font-size:13px; }
  .card .body { padding:14px 16px 16px; position:relative; }
  .card .close { position:absolute; right:10px; top:10px; border:0; background:none; font-size:22px; line-height:1; cursor:pointer; color:var(--sub); }
  .card h2 { margin:0 28px 4px 0; font-size:16px; } .card h2 small { color:var(--sub); font-weight:500; margin-left:4px; }
  .card .price { font-size:20px; font-weight:800; letter-spacing:-0.02em; margin:0 0 10px; }
  .card .rank { display:inline-block; background:var(--accent); color:#fff; border-radius:999px; font-size:12px; padding:1px 8px; margin-bottom:6px; }
  .rows { border-top:1px solid var(--line); }
  .r { display:grid; grid-template-columns:76px 1fr; gap:8px; padding:8px 0; border-bottom:1px solid var(--line); }
  .r .k { color:var(--sub); }
  .chip { display:inline-block; background:var(--accent-weak); color:#3044b8; border-radius:999px; padding:1px 9px; font-size:12.5px; margin:0 4px 4px 0; }
  .warn { color:#c2410c; }
  .btns { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:12px; }
  .btns button { height:42px; border-radius:10px; font-size:14px; font-weight:700; cursor:pointer; }
  .b-kakao { background:var(--kakao); border:0; color:#191919; }
  .b-parent { width:100%; height:42px; margin-top:12px; border-radius:10px; border:0; background:var(--accent); color:#fff; font-size:14px;
              font-weight:700; cursor:pointer; }
  .m .b-parent { width:auto; padding:0 14px; height:36px; margin-top:10px; font-size:13px; }
  .b-line { background:#fff; border:1px solid #d4d8e3; color:var(--ink); }
  .note { font-size:12px; color:var(--sub); margin-top:10px; }
  /* 채팅 */
  .chat { display:flex; flex-direction:column; border-left:1px solid var(--line); min-height:0; background:#fff; }
  .msgs { flex:1; overflow-y:auto; padding:16px; display:flex; flex-direction:column; gap:10px; }
  .m { max-width:90%; padding:10px 14px; border-radius:16px; font-size:14px; white-space:pre-wrap; word-break:break-word; }
  .m.bot { background:#f3f4f8; align-self:flex-start; border-top-left-radius:6px; }
  .m.me { background:var(--accent); color:#fff; align-self:flex-end; border-top-right-radius:6px; }
  .m a { color:var(--accent); }
  .m .pick { display:block; margin-top:8px; cursor:pointer; }
  .m .tail { display:block; margin-top:10px; }
  .m .pick:hover b { text-decoration:underline; }
  .m .mode { display:inline-block; font-size:11.5px; font-weight:700; color:var(--accent); margin-bottom:2px; }
  .m.typing { color:var(--sub); }
  .sugg { display:flex; flex-wrap:wrap; gap:6px; padding:0 16px 10px; }
  .sugg button { border:1px solid #d4d8e3; background:#fff; border-radius:999px; padding:4px 11px; font-size:12.5px; cursor:pointer; color:var(--ink); }
  form { display:grid; grid-template-columns:1fr 72px; gap:8px; padding:12px; border-top:1px solid var(--line); }
  textarea { resize:none; height:58px; padding:10px 12px; border:2px solid var(--ink); border-radius:12px; font:inherit; font-size:14px; }
  form button { border:0; border-radius:12px; background:var(--accent); color:#fff; font-size:15px; font-weight:700; cursor:pointer; }
  form button:disabled { opacity:.5; }
  .toast { position:fixed; left:50%; bottom:28px; transform:translateX(-50%); background:#1b1f2a; color:#fff; padding:9px 16px; border-radius:10px;
           font-size:13px; z-index:99; opacity:0; transition:opacity .2s; pointer-events:none; }
  .toast.on { opacity:.95; }
  @media (max-width:900px) {
    body { display:block; height:auto; }
    .layout { display:block; }
    .mapwrap { height:58vh; }
    .nomap { padding:24px; }
    .card { left:8px; right:8px; top:auto; bottom:8px; width:auto; max-height:75%; }
    .photo { height:90px; }
    .chat { border-left:0; border-top:1px solid var(--line); }
    .msgs { max-height:none; }
  }
</style>
</head>
<body>
<header><h1><a href="/app">집핏</a></h1><p>내 생활에 딱 맞는 신촌·홍대 자취방</p></header>
<div class="layout">
  <div class="mapwrap">
    <div id="map"></div>
    <div class="nomap" id="nomap" hidden></div>
    <div class="card" id="card" hidden></div>
  </div>
  <section class="chat" aria-label="집핏 채팅">
    <div class="msgs" id="msgs"></div>
    <div class="sugg" id="sugg"></div>
    <form id="form"><textarea id="input" placeholder="예: 방 좀 찾아줘" aria-label="메시지"></textarea><button id="send">보내기</button></form>
  </section>
</div>
<div class="toast" id="toast"></div>
<script>
const CONFIG = __CONFIG__;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const DEFAULT_CENTER = { lat: 37.5552, lng: 126.9369 };  // 신촌역
const S = { pins: [], byId: new Map(), picks: [], tripById: new Map(), place: null, active: null, map: null, layer: [], placeLayer: [], details: new Map() };

function money(m) {
  if (m == null) return "확인 필요";
  const v = Math.round(m), eok = Math.floor(Math.abs(v) / 10000), rest = Math.abs(v) % 10000;
  if (!eok) return rest.toLocaleString() + "만원";
  return rest ? `${eok}억 ${rest.toLocaleString()}만원` : `${eok}억원`;
}
function toast(t) { const el = $("toast"); el.textContent = t; el.classList.add("on"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("on"), 2200); }
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) { const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
              const ok = document.execCommand("copy"); ta.remove(); return ok; }
}
async function tool(name, args) {
  const r = await fetch("/mcp", { method: "POST", headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }) });
  const d = await r.json();
  if (!d.result) throw new Error(d.error ? d.error.message : "도구 호출 실패");
  return d.result.structuredContent || JSON.parse(d.result.content[0].text);
}
function appLink(ids, place) {
  const q = new URLSearchParams();
  if (place) { q.set("lat", place.lat.toFixed(6)); q.set("lng", place.lng.toFixed(6)); if (place.r) q.set("r", place.r); }
  if (ids.length) q.set("ids", ids.join(","));
  if (place && place.name) q.set("place", place.name);
  return location.origin + "/app" + (q.toString() ? "?" + q : "");
}

/* ---------- 지도 ---------- */
function overlay(lat, lng, el, z, yAnchor) {
  const ov = new kakao.maps.CustomOverlay({ position: new kakao.maps.LatLng(lat, lng), content: el, zIndex: z, yAnchor: yAnchor ?? 0.5 });
  ov.setMap(S.map); return ov;
}
function drawRooms() {
  if (!S.map) return;
  for (const o of S.layer) o.setMap(null);
  S.layer = [];
  const pickSet = new Set(S.picks);
  for (const p of S.pins) {
    if (pickSet.has(p.id)) continue;
    const el = document.createElement("div"); el.className = "dot" + (p.id === S.active ? " active" : ""); el.title = p.id;
    el.onclick = () => openCard(p.id);
    S.layer.push(overlay(p.lat, p.lng, el, p.id === S.active ? 6 : 1));
  }
  S.picks.forEach((id, i) => {
    const p = S.byId.get(id); if (!p) return;
    const el = document.createElement("div"); el.className = "num" + (id === S.active ? " active" : "");
    el.innerHTML = `<span>${i + 1}</span>`; el.title = `${i + 1}순위 ${id}`; el.onclick = () => openCard(id);
    S.layer.push(overlay(p.lat, p.lng, el, 10 + (id === S.active ? 5 : 0), 1.15));
  });
}
function drawPlace() {
  if (!S.map) return;
  for (const o of S.placeLayer) o.setMap(null);
  S.placeLayer = [];
  const pl = S.place; if (!pl) return;
  const c = new kakao.maps.LatLng(pl.lat, pl.lng);
  if (pl.r) { const circle = new kakao.maps.Circle({ center: c, radius: pl.r, strokeWeight: 1.5, strokeColor: "#3b5bfd", strokeOpacity: .8,
                                                     fillColor: "#3b5bfd", fillOpacity: .07 }); circle.setMap(S.map); S.placeLayer.push(circle); }
  if (pl.name) { const el = document.createElement("div"); el.className = "placelabel"; el.textContent = pl.name; S.placeLayer.push(overlay(pl.lat, pl.lng, el, 30, 1.6)); }
}
function focusMap() {
  if (!S.map) return;
  const pts = S.picks.map(id => S.byId.get(id)).filter(Boolean).map(p => new kakao.maps.LatLng(p.lat, p.lng));
  if (S.place) pts.push(new kakao.maps.LatLng(S.place.lat, S.place.lng));
  if (pts.length > 1) { const b = new kakao.maps.LatLngBounds(); pts.forEach(x => b.extend(x)); S.map.setBounds(b, 80, 60, 60, 380); }
  else if (pts.length === 1) { S.map.setCenter(pts[0]); S.map.setLevel(4); }
}
function initMap() {
  const c = S.place || DEFAULT_CENTER;
  S.map = new kakao.maps.Map($("map"), { center: new kakao.maps.LatLng(c.lat, c.lng), level: 5 });
  S.map.addControl(new kakao.maps.ZoomControl(), kakao.maps.ControlPosition.TOPRIGHT);
  drawPlace(); drawRooms(); focusMap();
}
function noMap(msg) { $("map").hidden = true; const n = $("nomap"); n.hidden = false; n.textContent = msg; }
function loadScript(src) { return new Promise((ok, bad) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad; document.head.appendChild(s); }); }
async function loadKakao() {
  if (!CONFIG.kakaoKey) return noMap("지도는 카카오맵 JavaScript 키를 연결하면 보여요. 오른쪽 채팅으로 방을 찾아 보세요.");
  try {
    await loadScript("https://dapi.kakao.com/v2/maps/sdk.js?autoload=false&appkey=" + encodeURIComponent(CONFIG.kakaoKey));
    kakao.maps.load(initMap);
  } catch (e) { noMap("카카오맵을 불러오지 못했어요. 카카오 디벨로퍼스에 이 사이트 도메인이 등록됐는지 확인해 주세요."); }
  loadScript(`https://t1.kakaocdn.net/kakao_js_sdk/${CONFIG.sdk}/kakao.min.js`).then(() => {
    if (window.Kakao && !Kakao.isInitialized()) Kakao.init(CONFIG.kakaoKey);
  }).catch(() => {});
}

/* ---------- 매물 카드 ---------- */
async function detail(id) {
  if (!S.details.has(id)) S.details.set(id, fetch("/api/rooms?ids=" + encodeURIComponent(id)).then(r => r.json()).then(d => d.rooms[0]));
  return S.details.get(id);
}
async function openCard(id) {
  S.active = id; drawRooms();
  const box = $("card"); box.hidden = false; box.innerHTML = '<div class="body">불러오는 중…</div>';
  let d; try { d = await detail(id); } catch (e) { box.innerHTML = '<div class="body">매물 정보를 불러오지 못했어요.</div>'; return; }
  if (S.active !== id) return;
  if (!d || !d.ok) { box.innerHTML = `<div class="body">${esc(id)} 매물을 찾지 못했어요.</div>`; return; }
  const rank = S.picks.indexOf(id), trip = S.tripById.get(id);
  const chips = xs => xs.map(x => `<span class="chip">${esc(x)}</span>`).join("");
  const fac = Object.entries(d["주변시설_도보분"] || {}).filter(([, v]) => v != null).map(([k, v]) => `${k} ${v}분`);
  const row = (k, v, raw) => v ? `<div class="r"><div class="k">${esc(k)}</div><div>${raw ? v : esc(v)}</div></div>` : "";
  const warn = [d["반지하"] ? "반지하" : "", d["옥탑"] ? "옥탑" : ""].filter(Boolean);
  box.innerHTML = `<div class="photo">사진 준비 중 (시연용 가상 사진 예정)</div>
  <div class="body">
    <button class="close" aria-label="닫기">×</button>
    ${rank >= 0 ? `<span class="rank">${rank + 1}순위 추천</span>` : ""}
    <h2>${esc(d["동"])} ${esc(d["구조"])}<small>${esc(id)}</small></h2>
    <div class="price">${esc(cardPrice(id, d))}</div>
    <div class="rows">
      ${row("면적·층", `${esc(d["면적"])} · ${esc(d["층"])}` + (warn.length ? ` <span class="warn">(${esc(warn.join("·"))})</span>` : ""), true)}
      ${row("매달", `${money(d["월_고정비_만원"])} (월세+관리비)`)}
      ${row("입주", d["입주"] + (d["입주_메모"] ? ` · ${d["입주_메모"]}` : ""))}
      ${row("관리비 포함", d["관리비_포함"])}
      ${row("옵션", chips(d["옵션"] || []), true)}
      ${row("주변(도보)", chips(fac), true)}
      ${trip ? row(S.place && S.place.name ? S.place.name.slice(0, 6) : "학교까지", trip.text + (trip.source === "kakao" ? "" : " (추정)")) : ""}
      ${row("신촌역", d["신촌역_도보_분"] != null ? `도보 약 ${d["신촌역_도보_분"]}분` : "")}
    </div>
    <button class="b-parent" id="parent">부모님께 확인 카드 보내기</button>
    <div class="btns"><button class="b-kakao" id="share">카톡으로 공유</button><button class="b-line" id="ask">중개사에게 문의</button></div>
    <div class="note">${esc(d["데이터_기준일"] || "")} 기준 시연용 데이터예요. 계약 전 등기부·건축물대장을 꼭 확인하세요.</div>
  </div>`;
  box.querySelector(".close").onclick = () => { box.hidden = true; S.active = null; drawRooms(); };
  $("share").onclick = () => share(id, d);
  $("ask").onclick = () => inquiry(id);
  $("parent").onclick = () => sendParent({ room_id: id });
}
function cardPrice(id, d) {  // 전세는 "전세 1억원 / 관리비 8만원"처럼 읽기 쉽게, 월세는 매물 표기 그대로
  const p = S.byId.get(id);
  if (!p || p.deal !== "전세") return d["가격"];
  return `전세 ${money(p.deposit)}` + (p.maint != null ? ` / 관리비 ${money(p.maint)}` : "");
}
async function share(id, d) {
  const url = appLink([id], { lat: d["위도"], lng: d["경도"], r: 300, name: d["동"] });
  const text = `[집핏] ${d["동"]} ${d["구조"]} (${id})\n${cardPrice(id, d)}\n${d["면적"]} · ${d["층"]} · 입주 ${d["입주"]}`;
  return kakaoShare(text, url, "지도에서 보기");
}
async function kakaoShare(text, url, buttonTitle) {
  text = text.length > 200 ? text.slice(0, 199) + "…" : text;  // 카톡 텍스트 템플릿은 200자까지
  if (window.Kakao && Kakao.isInitialized && Kakao.isInitialized()) {
    try { Kakao.Share.sendDefault({ objectType: "text", text, link: { mobileWebUrl: url, webUrl: url }, buttonTitle }); return; } catch (e) {}
  }
  if (navigator.share) { try { await navigator.share({ title: "집핏", text, url }); return; } catch (e) { if (e.name === "AbortError") return; } }
  toast(await copy(text + "\n" + url) ? "보낼 내용을 복사했어요. 카톡에 붙여 넣어 보내세요." : "복사하지 못했어요.");
}
async function sendParent(args, prev) {  // 계약 전 점검 → 부모님 확인 카드 링크를 카톡으로
  try {
    const r = prev || await tool("precheck_contract", args);
    if (!r.parent_link) return toast(r.display_text || "카드를 만들지 못했어요.");
    await kakaoShare(r.parent_share_text || "[집핏] 자취방 계약 전 점검 — 부모님 확인용", r.parent_link, "확인 카드 보기");
  } catch (e) { toast("카드를 만들지 못했어요."); }
}
async function inquiry(id) {
  try {
    const r = await tool("get_room", { room_id: id });
    toast(await copy(r.inquiry_message) ? "중개사 문의 메시지를 복사했어요. 중개사무소에 보내 주세요." : "복사하지 못했어요.");
  } catch (e) { toast("문의 메시지를 만들지 못했어요."); }
}

/* ---------- 채팅 (간단 모드: 규칙으로 도구를 고른다) ---------- */
function say(html, who) {
  const el = document.createElement("div"); el.className = "m " + who; el.innerHTML = html;
  $("msgs").appendChild(el); $("msgs").scrollTop = $("msgs").scrollHeight; return el;
}
function linkify(t) { return esc(t).replace(/https?:\/\/[^\s)]+/g, u => `<a href="${u}">${u.includes("/app?") ? "지도에서 보기" : u}</a>`); }
function parse(text) {
  const t = text.replace(/\s+/g, " ");
  const id = (t.match(/\bL\s?(\d{3})\b/i) || [])[1];
  const flat = t.replace(/\s/g, "").toLowerCase();
  const place = CONFIG.places.find(n => flat.includes(n.replace(/\s/g, ""))) ||
                (CONFIG.categories || []).find(n => flat.includes(n));   // '헬스장 가까운 방' → 방마다 가장 가까운 헬스장
  const num = s => s == null ? null : parseFloat(s.replace(/,/g, ""));
  let dep = null, mon = null;
  const eok = t.match(/보증금\s*([\d.]+)\s*억/); if (eok) dep = Math.round(num(eok[1]) * 10000);
  const dm = t.match(/보증금\s*([\d,]+)(?!\s*억)/); if (!dep && dm) dep = num(dm[1]);
  const mm = t.match(/(?:월세?|한\s*달|매달|월\s*고정비)\s*([\d,]+)/); if (mm) mon = num(mm[1]);
  const jeonse = /전세/.test(t) && !/월세/.test(t);
  return { t, id: id ? "L" + id : null, place, dep, mon, jeonse };
}
async function handle(text) {
  const q = parse(text);
  if (q.id) {
    openCard(q.id);
    if (/(가격|시세|비싸|싼|괜찮|적당|실거래)/.test(q.t)) return toolReply("compare_market_price", { room_id: q.id });
    if (/(점검|안전|위험|등기|계약\s*전|사기|보증금 보호|부모)/.test(q.t)) return toolReply("precheck_contract", { room_id: q.id });
    if (/(특약|계약서)/.test(q.t)) return toolReply("draft_special_terms", { room_id: q.id });
    return toolReply("get_room", { room_id: q.id });
  }
  if (/(지원금|청년\s*월세|장학금)/.test(q.t)) return toolReply("check_housing_support", {});
  const args = { top_n: 3 };
  if (q.place) args.place = q.place;
  if (q.dep != null) args.max_deposit_manwon = q.dep;
  if (q.mon != null) args.max_monthly_manwon = q.mon;
  if (q.jeonse) args.deal = "전세";
  const r = await tool("search_rooms", args);
  if (!r.ok || !(r.items || []).length) return say(linkify(r.display_text || "조건에 맞는 방을 찾지 못했어요."), "bot");
  S.picks = r.items.map(x => x.room_id); S.tripById = new Map(r.items.map(x => [x.room_id, x.trip]));
  const u = r.map_link ? new URL(r.map_link) : null;
  S.place = u && u.searchParams.get("lat") ? { lat: +u.searchParams.get("lat"), lng: +u.searchParams.get("lng"), r: +(u.searchParams.get("r") || 0), name: r.place || u.searchParams.get("place") } : null;
  history.replaceState(null, "", appLink(S.picks, S.place));
  drawPlace(); drawRooms(); focusMap();
  const head = r.place ? `${esc(r.place)} 기준으로 조건에 맞는 방 ${r.count}곳 중 3곳을 골랐어요.` : `조건에 맞는 방 ${r.count}곳 중 3곳을 골랐어요. 학교나 역 이름을 같이 말하면 거리까지 따져 드려요.`;
  const items = r.items.map(x => {
    const price = x.deal === "전세" ? `전세 ${money(x.deposit_manwon)}` : `보증금 ${money(x.deposit_manwon)} / 월세 ${money(x.rent_manwon)}`;
    return `<span class="pick" data-id="${esc(x.room_id)}"><b>${x.rank}순위 · ${esc(x.title)}</b> (${esc(x.room_id)})\n${esc(price)} · 매달 ${esc(money(x.monthly_fixed_manwon))}`
      + `${x.pyeong ? " · " + esc(x.pyeong) + "평" : ""}${x.trip ? " · " + esc(x.trip.text) : ""}</span>`;
  }).join("");
  const el = say(`${head}${items}<span class="tail">번호를 누르면 지도에서 자세히 볼 수 있어요. "${esc(S.picks[0])} 가격 괜찮아?"처럼 물어봐도 돼요.</span>`, "bot");
  el.querySelectorAll(".pick").forEach(p => p.onclick = () => openCard(p.dataset.id));
  openCard(S.picks[0]);
  setSugg([`${S.picks[0]} 가격 괜찮아?`, `${S.picks[0]} 계약 전 점검`, `${S.picks[0]} 특약`]);
}
async function toolReply(name, args) {
  const r = await tool(name, args);
  const el = say(linkify(r.display_text || "결과를 읽지 못했어요."), "bot");
  if (name === "precheck_contract" && r.parent_link) {
    const b = document.createElement("button"); b.className = "b-parent"; b.textContent = "부모님께 확인 카드 보내기";
    b.onclick = () => sendParent(args, r); el.appendChild(document.createElement("br")); el.appendChild(b);
  }
}
function setSugg(list) {
  $("sugg").innerHTML = list.map(s => `<button type="button">${esc(s)}</button>`).join("");
  $("sugg").querySelectorAll("button").forEach(b => b.onclick = () => send(b.textContent));
}
async function send(text) {
  text = text.trim(); if (!text) return;
  say(esc(text), "me"); $("input").value = ""; $("send").disabled = true;
  const wait = say("찾고 있어요…", "bot typing");
  try { await handle(text); } catch (e) { say("잠시 문제가 생겼어요. 다시 시도해 주세요.", "bot"); }
  wait.remove(); $("send").disabled = false;
}

/* ---------- 시작 ---------- */
(async () => {
  const q = new URLSearchParams(location.search);
  const lat = parseFloat(q.get("lat")), lng = parseFloat(q.get("lng"));
  if (isFinite(lat) && isFinite(lng)) S.place = { lat, lng, r: parseInt(q.get("r") || "0", 10), name: q.get("place") || "" };
  S.picks = (q.get("ids") || "").split(",").map(s => s.trim().toUpperCase()).filter(Boolean);
  say(`<span class="mode">간단 모드</span>\n안녕하세요, <b>집핏</b>이에요! 학교·회사와 생활 동선에 맞는 신촌·홍대 자취방을 찾아 드려요.\n"연세대 근처 월 60 이하로 방 찾아줘"처럼 말해 보세요.\n\n이 창은 집핏 도구를 바로 불러 답해요. 자연스러운 대화는 카카오톡 집핏 에이전트에서 할 수 있어요.`, "bot");
  setSugg(["방 좀 찾아줘", "연세대 근처 월 60 이하", "홍대입구역 전세", "청년월세 지원금"]);
  $("form").onsubmit = e => { e.preventDefault(); send($("input").value); };
  $("input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send($("input").value); } });
  try { S.pins = (await (await fetch("/api/rooms")).json()).pins || []; } catch (e) { say("매물을 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.", "bot"); }
  S.byId = new Map(S.pins.map(p => [p.id, p]));
  S.picks = S.picks.filter(id => S.byId.has(id));
  loadKakao();
  if (S.picks.length) openCard(S.picks[0]);
})();
</script>
</body>
</html>
"""
