"""집핏 웹 (/app): 카카오맵 위에 매물을 보여 주는 화면과 매물 API(/api/rooms).

- /app?lat=&lng=&r=&ids=&place= : search_rooms의 '지도에서 보기' 링크 형식. ids 매물을 추천으로 강조하고
  place 위치와 반경 r(m)을 표시한다. 파라미터가 없으면 신촌역 중심으로 전체 매물을 보여 준다.
- 지도는 카카오맵 JavaScript SDK (환경 변수 KAKAO_JS_KEY, 카카오 디벨로퍼스 > 플랫폼 > Web에 이 사이트 도메인 등록 필요).
  키가 없으면 목록만 보여 준다.
- /api/rooms           → {"pins": [{id, lat, lng, deal, deposit, rent, dong, ...}]}
  /api/rooms?ids=L001,… → {"rooms": [매물 원본 객체]}  (한 번에 최대 50개)
"""
from __future__ import annotations

import json
import os
from typing import Any

from .rooms import Room

MAX_IDS = 50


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


def app_html() -> str:
    cfg = json.dumps({"kakaoKey": js_key()}).replace("<", "\\u003c")  # <script> 안에서 안전하게
    return APP_HTML.replace("__CONFIG__", cfg)


APP_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>집핏 ZipFit 지도</title>
<style>
  :root { --ink:#1b1f2a; --sub:#5f6577; --line:#e4e7ef; --bg:#f6f7fb; --accent:#3b5bfd; --pick:#ff6b2c; --ok:#13a36b; }
  * { box-sizing:border-box; }
  html, body { height:100%; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif;
         color:var(--ink); background:var(--bg); line-height:1.5; display:flex; flex-direction:column; }
  header { display:flex; align-items:center; gap:14px; padding:10px 16px; background:#fff; border-bottom:1px solid var(--line); flex:none; }
  header h1 { margin:0; font-size:18px; letter-spacing:-0.02em; white-space:nowrap; }
  header h1 a { color:inherit; text-decoration:none; } header h1 span { color:var(--accent); }
  .filters { display:flex; gap:8px; flex-wrap:wrap; align-items:center; font-size:13px; }
  .filters label { color:var(--sub); display:flex; align-items:center; gap:4px; }
  .filters input, .filters select { padding:6px 8px; border:1px solid var(--line); border-radius:8px; font-size:13px; background:#fff; }
  .filters input { width:76px; }
  .layout { flex:1; display:grid; grid-template-columns:380px 1fr; min-height:0; }
  aside { background:#fff; border-right:1px solid var(--line); overflow-y:auto; min-height:0; }
  .summary { padding:12px 16px; font-size:13px; color:var(--sub); border-bottom:1px solid var(--line); position:sticky; top:0; background:#fff; z-index:1; }
  .summary b { color:var(--ink); }
  .item { padding:12px 16px; border-bottom:1px solid var(--line); cursor:pointer; }
  .item:hover, .item.active { background:#f1f4ff; }
  .item .top { display:flex; justify-content:space-between; gap:8px; align-items:baseline; }
  .item .price { font-weight:700; font-size:15px; }
  .item .id { font-size:12px; color:var(--sub); }
  .item .meta { font-size:13px; color:var(--sub); }
  .tag { display:inline-block; font-size:11px; padding:1px 7px; border-radius:999px; background:#eef0f7; color:var(--sub); margin-right:4px; }
  .tag.pick { background:var(--pick); color:#fff; }
  #map { width:100%; height:100%; background:#e9ecf3; }
  .mapwrap { position:relative; min-height:0; }
  .nomap { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; text-align:center; padding:24px; color:var(--sub); font-size:14px; }
  .chip { background:#fff; border:1px solid var(--accent); color:var(--accent); border-radius:999px; padding:2px 8px; font-size:12px; font-weight:700;
          white-space:nowrap; box-shadow:0 1px 3px rgba(0,0,0,.15); cursor:pointer; }
  .chip.pick { background:var(--pick); border-color:var(--pick); color:#fff; z-index:3; }
  .chip.active { background:var(--accent); color:#fff; }
  .dotm { width:9px; height:9px; border-radius:50%; background:var(--accent); border:1.5px solid #fff; box-shadow:0 0 2px rgba(0,0,0,.4); cursor:pointer; }
  .dotm.pick { background:var(--pick); width:13px; height:13px; }
  .placepin { background:var(--ink); color:#fff; border-radius:8px; padding:3px 9px; font-size:12px; font-weight:700; white-space:nowrap; transform:translateY(-130%); }
  .detail { position:absolute; right:16px; top:16px; width:340px; max-height:calc(100% - 32px); overflow-y:auto; background:#fff;
            border:1px solid var(--line); border-radius:14px; box-shadow:0 6px 24px rgba(0,0,0,.12); padding:16px; z-index:10; font-size:14px; }
  .detail[hidden] { display:none; }
  .detail h2 { margin:0 0 2px; font-size:17px; }
  .detail .close { position:absolute; right:10px; top:8px; border:0; background:none; font-size:20px; cursor:pointer; color:var(--sub); }
  .detail dl { display:grid; grid-template-columns:84px 1fr; gap:4px 8px; margin:10px 0; }
  .detail dt { color:var(--sub); } .detail dd { margin:0; }
  .detail .ask { background:var(--bg); border-radius:10px; padding:10px 12px; font-size:13px; color:var(--sub); }
  .empty { padding:24px 16px; color:var(--sub); font-size:14px; }
  footer { font-size:11px; color:var(--sub); padding:6px 16px; background:#fff; border-top:1px solid var(--line); flex:none; }
  @media (max-width:760px) {
    header { flex-direction:column; align-items:flex-start; gap:8px; }
    .layout { grid-template-columns:1fr; grid-template-rows:46vh auto; }
    .mapwrap { order:-1; } aside { border-right:0; overflow:visible; }
    .detail { left:8px; right:8px; top:auto; bottom:8px; width:auto; max-height:70%; }
    body { display:block; } .layout { display:grid; }
  }
</style>
</head>
<body>
<header>
  <h1><a href="/"><span>집핏</span> 지도</a></h1>
  <div class="filters">
    <label>거래 <select id="deal"><option value="">전체</option><option>월세</option><option>전세</option></select></label>
    <label>보증금 ≤ <input id="dep" type="number" inputmode="numeric" placeholder="만원"></label>
    <label>월 고정비 ≤ <input id="mon" type="number" inputmode="numeric" placeholder="만원"></label>
    <label>구조 <select id="struct"><option value="">전체</option></select></label>
    <label><input id="nobase" type="checkbox" style="width:auto"> 반지하 빼기</label>
    <label id="pickwrap" hidden><input id="pickonly" type="checkbox" style="width:auto"> 추천만</label>
  </div>
</header>
<div class="layout">
  <aside><div class="summary" id="summary">매물을 불러오고 있어요…</div><div id="list"></div></aside>
  <div class="mapwrap">
    <div id="map"></div>
    <div class="nomap" id="nomap" hidden></div>
    <div class="detail" id="detail" hidden></div>
  </div>
</div>
<footer>매물 정보는 집핏 데이터 기준이에요. 실제 계약 전에는 등기부·건축물대장을 꼭 확인하세요. · 지도 © Kakao</footer>
<script>
const CONFIG = __CONFIG__;
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const q = new URLSearchParams(location.search);
const picks = (q.get("ids") || "").split(",").map(s => s.trim().toUpperCase()).filter(Boolean);
const place = { lat: parseFloat(q.get("lat")), lng: parseFloat(q.get("lng")), r: parseInt(q.get("r") || "0", 10), name: q.get("place") || "" };
const hasPlace = isFinite(place.lat) && isFinite(place.lng);
const center = hasPlace ? place : { lat: 37.5552, lng: 126.9369 };  // 신촌역
let pins = [], shown = [], map = null, overlays = new Map(), activeId = null, detailCache = new Map();

function money(m) {
  if (m == null) return "확인 필요";
  const v = Math.round(m), eok = Math.floor(Math.abs(v) / 10000), rest = Math.abs(v) % 10000;
  if (!eok) return rest.toLocaleString() + "만원";
  return rest ? `${eok}억 ${rest.toLocaleString()}만원` : `${eok}억원`;
}
const priceShort = p => p.deal === "전세" ? `전세 ${p.deposit >= 10000 ? (p.deposit / 10000).toFixed(1).replace(/\\.0$/, "") + "억" : p.deposit}` : `${p.deposit}/${p.rent}`;
const priceLong = p => p.deal === "전세" ? `전세 ${money(p.deposit)}` : `보증금 ${money(p.deposit)} / 월세 ${money(p.rent)}`;
const isPick = p => picks.includes(p.id.toUpperCase());
function distM(a, b) {
  const R = 6371008.8, r = x => x * Math.PI / 180, dl = r(b.lng - a.lng), dp = r(b.lat - a.lat);
  const h = Math.sin(dp / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(b.lat)) * Math.sin(dl / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

function filtered() {
  const deal = $("deal").value, dep = parseFloat($("dep").value), mon = parseFloat($("mon").value), st = $("struct").value;
  const pickOnly = $("pickonly").checked, nobase = $("nobase").checked;
  return pins.filter(p => (!deal || p.deal === deal) && (!isFinite(dep) || p.deposit <= dep) && (!isFinite(mon) || p.monthly_fixed <= mon)
    && (!st || p.structure === st) && (!nobase || !p.semi_basement) && (!pickOnly || isPick(p)));
}
function sortKey(p) {  // 추천 순서 → 거리(위치가 있으면) → 월 고정비 → 매물ID (항상 같은 순서)
  const pi = picks.indexOf(p.id.toUpperCase());
  return [pi < 0 ? 1e9 : pi, hasPlace ? Math.round(distM(place, p) / 50) : 0, p.monthly_fixed, p.id];
}
function cmp(a, b) { const x = sortKey(a), y = sortKey(b); for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1; return 0; }

function renderList() {
  shown = filtered().sort(cmp);
  const n = shown.length, pk = shown.filter(isPick).length;
  $("summary").innerHTML = `<b>${n.toLocaleString()}</b>개 매물` + (picks.length ? ` · 추천 <b>${pk}</b>개` : "")
    + (hasPlace && place.name ? ` · ${esc(place.name)} 기준` : "");
  $("list").innerHTML = n ? shown.map(p => `
    <div class="item${p.id === activeId ? " active" : ""}" data-id="${esc(p.id)}">
      <div class="top"><span class="price">${esc(priceLong(p))}</span><span class="id">${esc(p.id)}</span></div>
      <div>${isPick(p) ? '<span class="tag pick">추천</span>' : ""}<span class="tag">${esc(p.dong)}</span><span class="tag">${esc(p.structure)}</span></div>
      <div class="meta">매달 ${esc(money(p.monthly_fixed))}${p.maint == null ? "(관리비 미확인)" : ""} · ${p.pyeong ? esc(p.pyeong) + "평 · " : ""}${esc(p.floor)}${hasPlace ? " · " + Math.round(distM(place, p)).toLocaleString() + "m" : ""}</div>
    </div>`).join("") : '<div class="empty">조건에 맞는 매물이 없어요. 조건을 넓혀 보세요.</div>';
  for (const el of document.querySelectorAll(".item")) el.onclick = () => select(el.dataset.id, true);
  syncMarkers();
}

function markerEl(p, small) {
  const el = document.createElement("div");
  el.className = (small ? "dotm" : "chip") + (isPick(p) ? " pick" : "") + (p.id === activeId && !small ? " active" : "");
  if (!small) el.textContent = priceShort(p);
  el.title = `${p.id} · ${priceLong(p)}`;
  el.onclick = () => select(p.id, false);
  return el;
}
function syncMarkers() {
  if (!map) return;
  const small = map.getLevel() >= 6, visible = new Set(shown.map(p => p.id));
  for (const [id, ov] of overlays) ov.setMap(null);
  overlays.clear();
  for (const p of shown) {
    if (!visible.has(p.id)) continue;
    const ov = new kakao.maps.CustomOverlay({ position: new kakao.maps.LatLng(p.lat, p.lng), content: markerEl(p, small && !isPick(p)),
                                              yAnchor: 0.5, zIndex: isPick(p) ? 3 : (p.id === activeId ? 4 : 1) });
    ov.setMap(map); overlays.set(p.id, ov);
  }
}

async function detail(id) {
  if (detailCache.has(id)) return detailCache.get(id);
  const r = await fetch("/api/rooms?ids=" + encodeURIComponent(id));
  const d = (await r.json()).rooms[0];
  detailCache.set(id, d); return d;
}
async function select(id, pan) {
  activeId = id; renderList();
  const p = pins.find(x => x.id === id);
  if (map && p && pan) map.panTo(new kakao.maps.LatLng(p.lat, p.lng));
  const el = document.querySelector(`.item[data-id="${CSS.escape(id)}"]`);
  if (el && !pan) el.scrollIntoView({ block: "nearest" });
  const box = $("detail"); box.hidden = false; box.innerHTML = "불러오는 중…";
  let d; try { d = await detail(id); } catch (e) { box.textContent = "상세 정보를 불러오지 못했어요."; return; }
  if (activeId !== id) return;
  const fac = Object.entries(d["주변시설_도보분"] || {}).filter(([, v]) => v != null).sort((a, b) => a[1] - b[1]).map(([k, v]) => `${k} ${v}분`).join(", ");
  const row = (k, v) => v ? `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>` : "";
  box.innerHTML = `<button class="close" aria-label="닫기">×</button>
    <h2>${esc(d["동"])} ${esc(d["구조"])}</h2>
    <div>${isPick(p) ? '<span class="tag pick">추천</span>' : ""}<span class="tag">${esc(id)}</span>${d["반지하"] ? '<span class="tag">반지하</span>' : ""}${d["옥탑"] ? '<span class="tag">옥탑</span>' : ""}</div>
    <dl>${row("가격", d["가격"])}${row("매달 고정비", p ? money(p.monthly_fixed) : "")}${row("면적", d["면적"])}${row("층", d["층"])}
      ${row("입주", d["입주"] + (d["입주_메모"] ? ` (${d["입주_메모"]})` : ""))}${row("관리비 포함", d["관리비_포함"])}${row("관리비 별도", d["관리비_미포함"])}
      ${row("옵션", (d["옵션"] || []).join(", "))}${row("가까운 역", (d["인근역"] || []).join(", "))}${row("주변 시설", fac)}
      ${row("욕실·주차", [d["욕실"] != null ? `욕실 ${d["욕실"]}` : "", d["주차"] === true ? "주차 가능" : d["주차"] === false ? "주차 불가" : ""].filter(Boolean).join(" · "))}
      ${row("등록일", d["등록일"])}</dl>
    <div class="ask">집핏 에이전트에게 "${esc(id)} 가격 괜찮아?", "${esc(id)} 계약 전에 뭘 확인해야 해?"처럼 물어보세요.</div>`;
  box.querySelector(".close").onclick = () => { box.hidden = true; activeId = null; renderList(); };
}

function initMap() {
  const c = new kakao.maps.LatLng(center.lat, center.lng);
  const level = hasPlace && place.r ? (place.r <= 400 ? 4 : place.r <= 900 ? 5 : place.r <= 1800 ? 6 : 7) : 5;
  map = new kakao.maps.Map($("map"), { center: c, level });
  map.addControl(new kakao.maps.ZoomControl(), kakao.maps.ControlPosition.RIGHT);
  if (hasPlace) {
    const el = document.createElement("div"); el.className = "placepin"; el.textContent = place.name || "기준 위치";
    new kakao.maps.CustomOverlay({ position: c, content: el, yAnchor: 0, zIndex: 5 }).setMap(map);
    if (place.r) new kakao.maps.Circle({ center: c, radius: place.r, strokeWeight: 1.5, strokeColor: "#3b5bfd", strokeOpacity: 0.7,
                                         fillColor: "#3b5bfd", fillOpacity: 0.06 }).setMap(map);
  }
  kakao.maps.event.addListener(map, "zoom_changed", syncMarkers);
  syncMarkers();
}
function noMap(msg) { $("map").hidden = true; const n = $("nomap"); n.hidden = false; n.textContent = msg; }
function loadMap() {
  if (!CONFIG.kakaoKey) return noMap("지도는 카카오맵 JavaScript 키를 연결하면 보여요. 왼쪽 목록에서 매물을 볼 수 있어요.");
  const s = document.createElement("script");
  s.src = "https://dapi.kakao.com/v2/maps/sdk.js?autoload=false&appkey=" + encodeURIComponent(CONFIG.kakaoKey);
  s.onload = () => kakao.maps.load(initMap);
  s.onerror = () => noMap("카카오맵을 불러오지 못했어요. 카카오 디벨로퍼스에 이 사이트 도메인이 등록됐는지 확인해 주세요.");
  document.head.appendChild(s);
}

(async () => {
  for (const id of ["deal", "dep", "mon", "struct", "nobase", "pickonly"]) $(id).addEventListener("input", () => { activeId = null; $("detail").hidden = true; renderList(); });
  if (picks.length) { $("pickwrap").hidden = false; }
  try {
    pins = (await (await fetch("/api/rooms")).json()).pins || [];
  } catch (e) { $("summary").textContent = "매물을 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요."; return; }
  const structs = [...new Set(pins.map(p => p.structure))].sort();
  $("struct").innerHTML = '<option value="">전체</option>' + structs.map(s => `<option>${esc(s)}</option>`).join("");
  renderList();
  loadMap();
  const only = pins.filter(isPick);
  if (only.length === 1) select(only[0].id, false);
})();
</script>
</body>
</html>
"""
