"""부모님 확인 카드 공유 링크 (/card?d=...).

계약 전 점검에 넣은 값을 주소에 담아 두고, 링크를 열면 같은 값으로 점검을 다시 계산해 카드를 보여 준다.
- 같은 값 → 같은 주소(키 정렬·빈 값 제외)라 링크가 늘 같은 카드를 연다.
- 정확한 주소는 담지 않는다(건축물대장에서 확인한 용도만 담음). 개인 정보 없이 매물 번호와 등기부 확인 결과만.
"""
from __future__ import annotations

import base64
import html
import json
import os
import re
from typing import Any

from .search import WEB_APP_URL, money

# precheck_contract 인자 중 링크에 담는 것과 타입
CARD_FIELDS: dict[str, type] = {
    "room_id": str, "deposit_manwon": int, "monthly_rent_manwon": int, "region": str,
    "owner_matches_landlord": bool, "trust_registered": bool, "seizure_or_auction": bool,
    "mortgage_max_claim_manwon": int, "mortgage_set_date": str, "senior_deposits_manwon": int,
    "estimated_value_manwon": int, "building_use": str, "illegal_building": bool,
    "tax_arrears_checked": bool, "broker_checked": bool,
}
MAX_TOKEN = 1500


def base_url() -> str:
    env = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    return env or re.sub(r"/app/?$", "", WEB_APP_URL.rstrip("/"))


def _clean(args: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, t in CARD_FIELDS.items():
        v = args.get(k)
        if v is None:
            continue
        if t is bool and isinstance(v, bool):
            out[k] = v
        elif t is int and isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 10_000_000:
            out[k] = int(v)
        elif t is str and isinstance(v, str) and 0 < len(v.strip()) <= 40:
            out[k] = v.strip()
    if "room_id" in out:
        out["room_id"] = out["room_id"].upper()
    return out


def encode_card(args: dict[str, Any]) -> str:
    raw = json.dumps(_clean(args), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_card(token: str) -> dict[str, Any]:
    if not token or len(token) > MAX_TOKEN or not re.fullmatch(r"[A-Za-z0-9_-]+", token):
        raise ValueError("bad token")
    data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("bad token")
    return _clean(data)


def card_url(args: dict[str, Any]) -> str:
    return f"{base_url()}/card?d={encode_card(args)}"


def kakao_summary(result: dict[str, Any], limit: int = 200) -> str:
    """카톡 공유(텍스트 템플릿) 본문: 카드의 앞부분(제목·방·고정비·보증금·판정)만, 최대 200자."""
    lines = []
    for line in (result.get("parent_card") or "").splitlines():
        if line.startswith("·"):
            break
        lines.append(line)
    text = "\n".join(lines)
    return text if len(text) <= limit else text[: limit - 1] + "…"


VERDICT_COLOR = {"안전": ("#e7f7ef", "#0f7a4f"), "확인 필요": ("#fff4e0", "#a15c00"), "위험": ("#fdecec", "#b42318")}


def card_html(result: dict[str, Any], args: dict[str, Any]) -> str:
    e = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    lines = (result.get("parent_card") or "").splitlines()
    head = [ln for ln in lines[1:] if not ln.startswith(("·", "(")) and not re.match(r"\d+\.", ln) and ln != "송금 전 꼭 확인해 주세요"]
    info = [ln.split(": ", 1) for ln in head if ": " in ln and not ln.startswith("안전 판정")]
    verdict = result.get("verdict") or "확인 필요"
    bg, fg = VERDICT_COLOR.get(verdict, VERDICT_COLOR["확인 필요"])
    findings = result.get("findings") or []
    order = {"위험": 0, "확인 필요": 1, "안전": 2}
    items = sorted(findings, key=lambda f: order.get(f.get("level"), 3))
    steps = [re.sub(r"^\d+\.\s*", "", ln) for ln in lines if re.match(r"\d+\.", ln)]
    rid = args.get("room_id")
    app_link = f"{WEB_APP_URL}?ids={rid}" if rid else WEB_APP_URL
    title = f"[집핏] 부모님 확인 카드{' · ' + rid if rid else ''}"
    room_line = next((v for k, v in info if k == "방"), "")
    desc = f"안전 판정: {verdict}" + (f" · {room_line}" if room_line else "")
    level_cls = {"위험": "bad", "확인 필요": "mid", "안전": "ok"}
    rows = "".join(f'<div class="kv"><span>{e(k)}</span><b>{e(v)}</b></div>' for k, v in info)
    fitems = "".join(f'<li class="{level_cls.get(f.get("level"), "mid")}"><span class="lv">{e(f.get("level"))}</span>'
                     f'<b>{e(f.get("item"))}</b> {e(f.get("text"))}</li>' for f in items)
    protect = (result.get("small_tenant") or {}).get("text")
    srows = "".join(f"<li>{e(s)}</li>" for s in steps)
    from .webapp import KAKAO_SDK_VERSION, js_key
    share_cfg = json.dumps({"kakaoKey": js_key(), "sdk": KAKAO_SDK_VERSION, "text": kakao_summary(result), "url": card_url(args)},
                           ensure_ascii=False).replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:type" content="website">
<style>
 :root {{ --ink:#1b1f2a; --sub:#5f6577; --line:#e4e7ef; --accent:#3b5bfd; }}
 * {{ box-sizing:border-box; }}
 body {{ margin:0; background:#f6f7fb; color:var(--ink); line-height:1.55;
        font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Pretendard","Noto Sans KR",sans-serif; }}
 main {{ max-width:560px; margin:0 auto; padding:20px 16px 40px; }}
 .brand {{ color:var(--accent); font-weight:800; font-size:15px; }}
 h1 {{ font-size:21px; margin:2px 0 14px; letter-spacing:-0.02em; }}
 .box {{ background:#fff; border:1px solid var(--line); border-radius:16px; padding:16px; margin-bottom:12px; }}
 .verdict {{ display:inline-block; background:{bg}; color:{fg}; font-weight:800; border-radius:999px; padding:4px 12px; font-size:15px; }}
 .kv {{ display:flex; justify-content:space-between; gap:12px; padding:7px 0; border-bottom:1px solid var(--line); font-size:14.5px; }}
 .kv:last-child {{ border-bottom:0; }} .kv span {{ color:var(--sub); flex:none; }} .kv b {{ text-align:right; font-weight:600; }}
 h2 {{ font-size:15px; margin:0 0 8px; }}
 ul, ol {{ margin:0; padding-left:0; list-style:none; }}
 li {{ padding:8px 0; border-bottom:1px solid var(--line); font-size:14px; }} li:last-child {{ border-bottom:0; }}
 .lv {{ display:inline-block; font-size:11.5px; font-weight:700; border-radius:6px; padding:0 6px; margin-right:6px; }}
 li.bad .lv {{ background:#fdecec; color:#b42318; }} li.mid .lv {{ background:#fff4e0; color:#a15c00; }} li.ok .lv {{ background:#e7f7ef; color:#0f7a4f; }}
 ol {{ counter-reset:n; }} ol li {{ counter-increment:n; padding-left:28px; position:relative; }}
 ol li::before {{ content:counter(n); position:absolute; left:0; top:8px; width:20px; height:20px; border-radius:50%; background:var(--accent);
                 color:#fff; font-size:12px; font-weight:700; display:flex; align-items:center; justify-content:center; }}
 .protect {{ font-size:14px; }}
 a.btn, button.kakao {{ display:block; width:100%; text-align:center; text-decoration:none; font-weight:700; border-radius:12px; padding:12px;
                       font-size:15px; font-family:inherit; border:0; cursor:pointer; }}
 a.btn {{ background:#fff; color:var(--accent); border:1px solid var(--accent); margin-top:8px; }}
 button.kakao {{ background:#fee500; color:#191919; }}
 #toast {{ position:fixed; left:50%; bottom:24px; transform:translateX(-50%); background:#1b1f2a; color:#fff; font-size:14px;
          padding:10px 14px; border-radius:10px; display:none; max-width:90%; }}
 .foot {{ font-size:12px; color:var(--sub); margin-top:12px; }}
</style></head>
<body><main>
 <div class="brand">집핏 ZipFit</div>
 <h1>자취방 계약 전 점검 · 부모님 확인 카드</h1>
 <div class="box"><div style="margin-bottom:10px">안전 판정 <span class="verdict">{e(verdict)}</span></div>{rows}</div>
 <div class="box"><h2>점검 항목</h2><ul>{fitems}</ul></div>
 {f'<div class="box"><h2>보증금 보호</h2><div class="protect">{e(protect)}</div></div>' if protect else ''}
 {f'<div class="box"><h2>송금 전 꼭 확인해 주세요</h2><ol>{srows}</ol></div>' if srows else ''}
 <button class="kakao" id="share" type="button">카톡으로 보내기</button>
 <a class="btn" href="{e(app_link)}">매물 지도에서 보기</a>
 <div class="foot">집핏 점검표 결과이며 법률 자문이 아니에요. 등기부등본·건축물대장은 계약 전에 직접 확인해 주세요.</div>
</main><div id="toast"></div>
<script>
const CFG = {share_cfg};
function toast(t) {{ const el = document.getElementById("toast"); el.textContent = t; el.style.display = "block";
  clearTimeout(toast.t); toast.t = setTimeout(() => el.style.display = "none", 2600); }}
async function copy(text) {{
  try {{ await navigator.clipboard.writeText(text); return true; }}
  catch (e) {{ const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
              const ok = document.execCommand("copy"); ta.remove(); return ok; }}
}}
if (CFG.kakaoKey) {{
  const sc = document.createElement("script");
  sc.src = "https://t1.kakaocdn.net/kakao_js_sdk/" + CFG.sdk + "/kakao.min.js";
  sc.onload = () => {{ try {{ if (window.Kakao && !Kakao.isInitialized()) Kakao.init(CFG.kakaoKey); }} catch (e) {{}} }};
  document.head.appendChild(sc);
}}
document.getElementById("share").onclick = async () => {{
  const text = CFG.text.length > 200 ? CFG.text.slice(0, 199) + "…" : CFG.text;  // 카톡 텍스트 템플릿은 200자까지
  if (window.Kakao && Kakao.isInitialized && Kakao.isInitialized()) {{
    try {{ Kakao.Share.sendDefault({{ objectType: "text", text, link: {{ mobileWebUrl: CFG.url, webUrl: CFG.url }}, buttonTitle: "확인 카드 보기" }}); return; }} catch (e) {{}}
  }}
  if (navigator.share) {{ try {{ await navigator.share({{ title: "집핏 부모님 확인 카드", text, url: CFG.url }}); return; }} catch (e) {{ if (e.name === "AbortError") return; }} }}
  toast(await copy(text + "\\n" + CFG.url) ? "보낼 내용을 복사했어요. 카톡에 붙여 넣어 보내세요." : "복사하지 못했어요.");
}};
</script></body></html>"""


def error_html(msg: str) -> str:
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>집핏</title></head><body style="font-family:sans-serif;padding:24px">{html.escape(msg)} '
            f'<a href="{html.escape(WEB_APP_URL)}">집핏 지도로 가기</a></body></html>')


__all__ = ["card_url", "encode_card", "decode_card", "card_html", "kakao_summary", "error_html", "money"]
