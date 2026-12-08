"""매물 확정 후 계약 단계 점검 (웹 /v2 전용, 아직 MCP 도구 아님).

- registry_report: 등기부 점검(precheck 결과)을 소유권 · 집주인 · 담보와 보증금 · 건물 네 묶음으로 나누고,
  항목마다 사유 코드와 다음 행동을 붙인다. 등기부에서 더 읽은 값(가처분·가등기·임차권등기)과
  등기부에 없는 확인(신분증·확정일자 부여현황)도 함께 판정한다. (등기체크)
- contract_check: 계약서에 적힌 값을 등기부·매물·추천 특약과 대조한다. (계약똑똑)
- balance_recheck: 잔금 날 다시 연 등기부를 처음 점검 때와 비교한다.

판정은 모두 고정 규칙이라 같은 입력이면 같은 결과가 나온다. 이름·주소·계좌는 저장하지 않고 비교에만 쓴다.
확정되면 이 함수들을 MCP 도구(precheck_contract 확장, check_contract)로 옮긴다.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .search import money

LEVELS = ["안전", "확인 필요", "위험"]
CONCLUSION = {"안전": "진행해도 돼요", "확인 필요": "확인한 뒤 진행하세요", "위험": "계약을 멈추세요"}
DISCLAIMER = "(집핏 점검표 결과이며 법률 자문이 아니에요. 최종 확인은 중개사·전문가와 함께 하세요.)"

# 묶음과 사유 코드: precheck 항목 이름 → (묶음, 코드)
GROUPS = ["소유권", "집주인", "담보와 보증금", "건물"]
ITEM_GROUP = {
    "소유자": ("소유권", "OWN-1"), "신탁": ("소유권", "OWN-2"), "가처분": ("소유권", "OWN-3"), "가등기": ("소유권", "OWN-4"),
    "압류·경매": ("집주인", "LDL-1"), "임차권등기": ("집주인", "LDL-2"), "체납 세금": ("집주인", "LDL-3"),
    "신분증": ("집주인", "LDL-4"), "중개사": ("집주인", "LDL-5"),
    "근저당": ("담보와 보증금", "DEP-1"), "부채 비율": ("담보와 보증금", "DEP-2"), "선순위 보증금": ("담보와 보증금", "DEP-3"),
    "확정일자 부여현황": ("담보와 보증금", "DEP-4"),
    "건물 용도": ("건물", "BLD-1"), "위반건축물": ("건물", "BLD-2"), "건축물대장": ("건물", "BLD-3"),
}
# (항목, 등급) → 다음 행동. 등급별 기본값은 항목 이름만으로 찾는다.
NEXT = {
    ("소유자", "위험"): "등기부 소유자 본인과 계약하세요. 대리인이면 위임장·인감증명서를 받고 소유자와 직접 통화하세요.",
    ("소유자", "확인 필요"): "집주인 신분증의 이름·생년월일을 등기부 갑구 소유자와 맞춰 보세요.",
    ("신탁", "위험"): "신탁원부를 떼서 수탁자(신탁회사) 동의서를 받기 전에는 계약하지 마세요.",
    ("가처분", "위험"): "소유권 다툼이 걸린 집이에요. 가처분이 말소되기 전에는 계약하지 마세요.",
    ("가등기", "위험"): "가등기한 사람이 나중에 소유자가 될 수 있어요. 말소 전에는 계약하지 마세요.",
    ("압류·경매", "위험"): "압류·경매가 풀리기 전에는 계약하지 마세요. 다른 방을 보는 게 안전해요.",
    ("임차권등기", "위험"): "전 세입자가 보증금을 못 돌려받은 기록이에요. 해결 전에는 계약하지 마세요.",
    ("체납 세금", "확인 필요"): "집주인에게 국세·지방세 납세증명서를 보여 달라고 하세요(계약 때 보여 줄 의무가 있어요).",
    ("신분증", "확인 필요"): "계약하는 날 집주인 신분증을 보고 등기부 소유자와 같은 사람인지 확인하세요.",
    ("중개사", "확인 필요"): "국가공간정보포털 부동산중개업 조회에서 중개사무소 등록번호를 확인하세요.",
    ("근저당", "확인 필요"): "등기부 을구의 근저당 채권최고액과 설정일을 넣어 주세요.",
    ("부채 비율", "확인 필요"): "집 시세(공시가격)를 알아보고, 근저당을 줄이는 특약을 넣을지 정하세요.",
    ("부채 비율", "위험"): "빚이 집값에 가까워요. 보증금을 낮추거나 다른 방을 보세요.",
    ("선순위 보증금", "확인 필요"): "집주인에게 확정일자 부여현황(먼저 들어온 세입자 보증금)을 보여 달라고 하세요.",
    ("확정일자 부여현황", "확인 필요"): "집주인에게 확정일자 부여현황을 받거나, 정보 제공에 동의해 달라고 하세요.",
    ("건물 용도", "확인 필요"): "주택이 아닌 용도라 전입·대출·보증보험이 막힐 수 있어요. 중개사에게 실제 용도를 확인하세요.",
    ("위반건축물", "확인 필요"): "정부24 건축물대장 첫 장 위쪽에 '위반건축물' 표시가 있는지 확인하세요.",
    ("건축물대장", "확인 필요"): "정부24에서 건축물대장을 열람해 용도와 위반건축물 표시를 확인하세요.",
}


def _tri(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


def registry_report(result: dict[str, Any], *, injunction: Any = None, provisional: Any = None, lease_registration: Any = None,
                    id_checked: Any = None, fixed_date_info: Any = None, senior_known: bool = False,
                    owner_matches: Any = None, trust: Any = None, seizure: Any = None, tax_checked: Any = None,
                    broker_checked: Any = None) -> dict[str, Any]:
    """precheck 결과에 등기부 추가 항목을 더해 묶음별 판정을 만든다. 확인된 '없음'도 안전 항목으로 보여 준다."""
    findings = [dict(f) for f in result.get("findings", [])]
    have = {f["item"] for f in findings}

    def add(level: str, item: str, text: str) -> None:
        findings.append({"level": level, "item": item, "text": text})

    for item, v, ok, text in (("소유자", owner_matches, True, "계약할 사람이 등기부 소유자예요."),
                              ("신탁", trust, False, "신탁등기가 없어요."),
                              ("압류·경매", seizure, False, "압류·가압류·경매 기록이 없어요."),
                              ("체납 세금", tax_checked, True, "납세증명서로 체납이 없음을 확인했어요."),
                              ("중개사", broker_checked, True, "중개사무소 등록을 확인했어요.")):
        if item not in have and _tri(v) is ok:
            add("안전", item, text)

    for item, v, risk in (("가처분", _tri(injunction), "갑구에 처분금지가처분이 있어요."),
                          ("가등기", _tri(provisional), "갑구에 가등기가 있어요."),
                          ("임차권등기", _tri(lease_registration), "임차권등기(명령) 기록이 있어요.")):
        if v is True:
            add("위험", item, risk)
        elif v is None:
            add("확인 필요", item, f"등기부에 {item} 기록이 있는지 확인해 주세요.")
        else:
            add("안전", item, f"{item} 기록이 없어요.")
    if _tri(id_checked) is True:
        add("안전", "신분증", "집주인 신분증과 등기부 소유자를 대조했어요.")
    else:
        add("확인 필요", "신분증", "집주인 신분증을 아직 확인하지 않았어요.")
    if _tri(fixed_date_info) is True:
        add("안전", "확정일자 부여현황", "먼저 들어온 세입자의 확정일자·보증금 정보를 받았어요.")
    else:
        add("확인 필요", "확정일자 부여현황", "먼저 들어온 세입자 보증금 정보(확정일자 부여현황)를 아직 받지 않았어요.")

    # 모르는 값은 '없음'으로 보지 않는다: 근저당 0인데 선순위 보증금을 모르면 그 부분은 말하지 않는다
    for f in findings:
        if f["item"] == "근저당" and f["level"] == "안전" and not senior_known:
            f["text"] = "을구에 근저당이 없어요."

    level = LEVELS[max((LEVELS.index(f["level"]) for f in findings), default=0)]
    protect = (result.get("small_tenant") or {}).get("text") or ""
    blockers = [f for f in findings if f["level"] == "위험" and f["item"] in ("압류·경매", "신탁", "가처분", "가등기", "임차권등기", "소유자")]
    if blockers:
        protect = "위험 항목이 있어 최우선변제 같은 보증금 보호를 기대하기 어려워요. 위험이 풀리기 전에는 돈을 보내지 마세요."

    groups: dict[str, list[dict[str, str]]] = {g: [] for g in GROUPS}
    for f in findings:
        g, code = ITEM_GROUP.get(f["item"], ("집주인", "ETC"))
        nxt = NEXT.get((f["item"], f["level"])) if f["level"] != "안전" else None
        groups[g].append({**f, "code": code, "next": nxt or ""})
    order = {lv: i for i, lv in enumerate(reversed(LEVELS))}
    bundles = []
    for g in GROUPS:
        items = sorted(groups[g], key=lambda x: (order[x["level"]], x["code"]))
        if not items:
            continue
        glevel = LEVELS[max(LEVELS.index(x["level"]) for x in items)]
        bundles.append({"name": g, "level": glevel, "items": items})

    lines = [f"등기부 점검: {level} — {CONCLUSION[level]}"]
    for b in bundles:
        lines.append(f"{b['name']}: {b['level']}")
        for x in b["items"]:
            if x["level"] != "안전":
                lines.append(f"- [{x['level']}] {x['item']}: {x['text']}" + (f" → {x['next']}" if x["next"] else ""))
    lines.append(f"보증금 보호: {protect}")
    lines.append(DISCLAIMER)
    return {"ok": True, "verdict": level, "conclusion": CONCLUSION[level], "bundles": bundles, "protect": protect,
            "building": result.get("building"), "address": result.get("address"),
            "parent_link": result.get("parent_link"), "parent_share_text": result.get("parent_share_text"),
            "display_text": "\n".join(lines)}


# ---------- 계약서 대조 ----------

MUST_TERMS = {   # 특약 태그 → 계약서 특약에 있으면 '들어갔다'고 볼 낱말(모두 들어 있어야 하는 묶음 중 하나라도)
    "권리 설정 금지": [("저당", "설정"), ("권리", "설정"), ("근저당", "설정")],
    "체납 세금": [("체납",), ("국세",), ("지방세",), ("납세",)],
    "보증금 반환": [("보증금", "반환"), ("보증금", "돌려")],
    "근저당 처리": [("말소",), ("감액",)],
    "송금 계좌": [("계좌",), ("예금주",)],
}
RISKY = [   # (낱말 묶음, 있으면 제외할 낱말, 등급, 설명) — 한 문장 안에 묶음의 낱말이 모두 있고 제외 낱말이 없으면 걸린다
    (("전입", "불가"), (), "위험", "전입신고를 못 하게 하는 문구예요. 전입신고를 못 하면 보증금을 보호받지 못해요."),
    (("전입신고", "하지"), (), "위험", "전입신고를 못 하게 하는 문구예요. 전입신고를 못 하면 보증금을 보호받지 못해요."),
    (("확정일자", "받지"), (), "위험", "확정일자를 못 받게 하는 문구예요. 보증금 우선순위를 잃어요."),
    (("임차인", "들어", "반환"), ("않", "미루지"), "확인 필요", "보증금 반환을 새 세입자에 묶는 문구예요. 계약이 끝나면 바로 돌려받는 것으로 고쳐 달라고 하세요."),
    (("임차인", "구해", "반환"), ("않", "미루지"), "확인 필요", "보증금 반환을 새 세입자에 묶는 문구예요. 계약이 끝나면 바로 돌려받는 것으로 고쳐 달라고 하세요."),
    (("원상복구", "일체"), (), "확인 필요", "원상복구 범위가 너무 넓어요. 자연스럽게 낡은 부분은 빼 달라고 하세요."),
    (("원상복구", "모든"), (), "확인 필요", "원상복구 범위가 너무 넓어요. 자연스럽게 낡은 부분은 빼 달라고 하세요."),
    (("수리", "임차인", "부담"), ("잘못", "고의", "과실"), "확인 필요", "수리비를 모두 세입자가 내는 문구예요. 옵션·시설 고장은 집주인 부담이 원칙이에요."),
    (("근저당", "추가"), (), "위험", "계약 뒤 근저당을 더 잡을 수 있게 하는 문구예요. 빼 달라고 하세요."),
    (("대출", "동의"), (), "확인 필요", "집주인 대출에 동의하는 문구예요. 보증금보다 빚이 앞설 수 있어요."),
]


def _norm_name(s: str | None) -> str:
    return re.sub(r"\s+", "", s or "")


def _norm_addr(s: str | None) -> str:
    s = (s or "").replace("서울특별시", "서울").replace("특별시", "").replace("광역시", "").replace("번지", "")
    return re.sub(r"[\s,()]", "", s)


def _nums(s: str | None) -> list[str]:
    return re.findall(r"\d+(?:-\d+)?", s or "")


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10]) if s else None
    except ValueError:
        return None


def _sentences(terms: list[str]) -> list[str]:
    out: list[str] = []
    for t in terms:
        out += [x.strip() for x in re.split(r"[\n.]", t) if x.strip()]
    return out


def contract_check(*, owner_name: str | None, landlord_name: str | None, agent_contract: bool = False,
                   registry_address: str | None, contract_address: str | None,
                   listed_deposit: int | None, listed_rent: int | None,
                   deposit: int | None, down_payment: int | None, middle_payment: int | None, balance: int | None,
                   rent: int | None, contract_date: str | None, balance_date: str | None, move_in_date: str | None,
                   special_terms: list[str] | None, account_holder: str | None,
                   has_mortgage: bool = False, parent_pays: bool = True) -> dict[str, Any]:
    """계약서 값을 대조해 맞음 / 다름 / 빠짐 / 주의 목록과 고쳐 달라는 문장을 만든다."""
    items: list[dict[str, str]] = []

    def add(status: str, item: str, text: str, fix: str = "") -> None:
        items.append({"status": status, "item": item, "text": text, "fix": fix})

    # 1. 임대인 = 등기부 소유자
    o, l = _norm_name(owner_name), _norm_name(landlord_name)
    if not o or not l:
        add("확인 필요", "임대인", "등기부 소유자와 계약서 임대인 이름을 둘 다 넣어야 비교할 수 있어요.")
    elif o == l:
        add("맞음", "임대인", "계약서 임대인이 등기부 소유자와 같아요.")
    elif agent_contract:
        add("확인 필요", "임대인", "대리인과 계약해요. 위임장과 인감증명서를 받고, 소유자와 직접 통화해 확인하세요.",
            "소유자 위임장과 인감증명서(발급 3개월 이내)를 보여 주세요.")
    else:
        add("다름", "임대인", "계약서 임대인 이름이 등기부 소유자와 달라요. 소유자 본인과 계약해야 해요.",
            "계약서 임대인을 등기부상 소유자로 고쳐 주세요.")
    # 2. 주소
    ra, ca = _norm_addr(registry_address), _norm_addr(contract_address)
    if not ra or not ca:
        add("확인 필요", "주소", "등기부 주소와 계약서 주소를 둘 다 넣어야 비교할 수 있어요.")
    elif ra == ca or (_nums(ra) and _nums(ra) == _nums(ca)):
        add("맞음", "주소", "계약서 주소(동·호수)가 등기부와 같아요.")
    else:
        add("다름", "주소", "계약서 주소가 등기부와 달라요. 동·호수 하나만 달라도 보증금 보호를 못 받을 수 있어요.",
            "계약서 주소를 등기부에 적힌 그대로(동·호수 포함) 고쳐 주세요.")
    # 3. 금액
    if deposit is None:
        add("확인 필요", "보증금", "계약서 보증금을 넣어 주세요.")
    else:
        parts = [x for x in (down_payment, middle_payment, balance) if x is not None]
        if down_payment is not None and balance is not None:
            total = sum(parts)
            if total == deposit:
                add("맞음", "계약금·잔금", f"계약금 {money(down_payment)} + " + (f"중도금 {money(middle_payment)} + " if middle_payment else "")
                    + f"잔금 {money(balance)} = 보증금 {money(deposit)}이에요.")
            else:
                add("다름", "계약금·잔금", f"계약금·잔금 합계 {money(total)}이 보증금 {money(deposit)}과 달라요.",
                    f"계약금과 잔금 합계가 보증금 {money(deposit)}이 되도록 고쳐 주세요.")
        else:
            add("확인 필요", "계약금·잔금", "계약금과 잔금을 넣으면 합계가 보증금과 맞는지 볼게요.")
        if listed_deposit is not None and deposit != listed_deposit:
            add("주의", "보증금", f"매물 정보의 보증금({money(listed_deposit)})과 달라요. 조정한 금액이면 괜찮아요.")
    if rent is not None and listed_rent is not None and rent != listed_rent:
        add("주의", "월세", f"매물 정보의 월세({money(listed_rent)})와 달라요. 조정한 금액이면 괜찮아요.")
    # 4. 날짜
    cd, bd, md = _d(contract_date), _d(balance_date), _d(move_in_date)
    if bd and md and bd > md:
        add("다름", "잔금일", "잔금일이 입주일보다 늦어요. 보통 잔금과 입주는 같은 날 해요.", "잔금일을 입주일과 같은 날로 맞춰 주세요.")
    if cd and bd and cd > bd:
        add("다름", "계약일", "계약일이 잔금일보다 늦어요. 날짜를 다시 확인하세요.", "계약일과 잔금일을 다시 확인해 주세요.")
    if bd and md and bd <= md and (not cd or cd <= bd):
        add("맞음", "날짜", "계약일 → 잔금일 → 입주일 순서가 맞아요.")
    # 5. 송금 계좌
    h = _norm_name(account_holder)
    if not h:
        add("확인 필요", "송금 계좌", "보증금을 보낼 계좌의 예금주 이름을 넣어 주세요(계좌번호는 넣지 마세요).")
    elif o and h == o:
        add("맞음", "송금 계좌", "예금주가 등기부 소유자와 같아요.")
    elif o:
        add("다름", "송금 계좌", "예금주가 등기부 소유자가 아니에요. 소유자 명의 계좌로만 보내세요.", "보증금은 등기부상 소유자 명의 계좌로 받아 주세요.")
    # 6. 특약
    sents = _sentences(special_terms or [])
    risky_hits = [(sent, level, why) for sent in sents for words, skip, level, why in RISKY
                  if all(w in sent for w in words) and not any(w in sent for w in skip)]
    bad = {sent for sent, _, _ in risky_hits}
    joined = " ".join(x for x in sents if x not in bad)   # 불리한 문장은 필수 특약으로 세지 않는다
    need = ["권리 설정 금지", "체납 세금", "보증금 반환"] + (["근저당 처리"] if has_mortgage else []) + (["송금 계좌"] if parent_pays else [])
    for tag in need:
        if any(all(w in joined for w in group) for group in MUST_TERMS[tag]):
            add("맞음", f"특약: {tag}", "계약서에 들어갔어요.")
        else:
            add("빠짐", f"특약: {tag}", "추천한 필수 특약이 계약서에 없어요.", f"'{tag}' 특약을 넣어 주세요.")
    seen: set[str] = set()
    for sent, level, why in risky_hits:
        if sent in seen:
            continue
        seen.add(sent)
        add("위험" if level == "위험" else "주의", "불리한 문구", f"“{sent[:40]}{'…' if len(sent) > 40 else ''}” — {why}",
            f"“{sent[:30]}{'…' if len(sent) > 30 else ''}” 문구를 빼거나 고쳐 주세요.")

    # 사람·주소·계좌가 다르거나 불리한 문구가 있으면 위험, 금액·날짜·특약 문제는 고치면 되는 '확인 필요'
    severe = any(x["status"] == "위험" or (x["status"] == "다름" and x["item"] in ("임대인", "주소", "송금 계좌")) for x in items)
    verdict = "위험" if severe else "확인 필요" if any(x["status"] != "맞음" for x in items) else "안전"
    order = {"위험": 0, "다름": 1, "빠짐": 2, "확인 필요": 3, "주의": 4, "맞음": 5}
    items.sort(key=lambda x: order[x["status"]])
    fixes = [x["fix"] for x in items if x["fix"] and x["status"] in ("다름", "빠짐", "위험", "주의", "확인 필요")]
    message = ("계약서 확인하다가 몇 가지 부탁드릴 게 있어요.\n" + "\n".join(f"{i}. {f}" for i, f in enumerate(fixes, 1))
               + "\n확인 부탁드려요. 감사합니다.") if fixes else ""
    counts = {s: sum(1 for x in items if x["status"] == s) for s in order}
    lines = [f"계약서 대조: {verdict} — " + ("고칠 곳이 없어요. 서명해도 되는지 마지막으로 중개사와 확인하세요." if verdict == "안전"
                                         else f"고칠 곳 {counts['다름'] + counts['위험'] + counts['빠짐']}곳 · 확인할 곳 {counts['확인 필요'] + counts['주의']}곳")]
    for x in items:
        if x["status"] != "맞음":
            lines.append(f"- [{x['status']}] {x['item']}: {x['text']}")
    lines.append(DISCLAIMER)
    return {"ok": True, "verdict": verdict, "items": items, "counts": counts, "fix_message": message, "display_text": "\n".join(lines)}


# ---------- 잔금 날 재점검 ----------

RECHECK_FIELDS = [   # (키, 이름, 생기면 위험한지)
    ("seizure_or_auction", "압류·가압류·경매", True), ("trust_registered", "신탁", True), ("injunction", "가처분", True),
    ("provisional", "가등기", True), ("lease_registration", "임차권등기", True),
]


def balance_recheck(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """처음 점검 때 등기부 값(before)과 잔금 날 다시 연 등기부 값(after)을 비교한다."""
    changes: list[dict[str, str]] = []
    if after.get("owner_same") is False:
        changes.append({"level": "위험", "item": "소유자", "text": "처음 점검 뒤 소유자가 바뀌었어요."})
    for key, name, _ in RECHECK_FIELDS:
        if after.get(key) is True and before.get(key) is not True:
            changes.append({"level": "위험", "item": name, "text": f"처음 점검 때 없던 {name} 기록이 새로 생겼어요."})
    b, a = before.get("mortgage_max_claim_manwon"), after.get("mortgage_max_claim_manwon")
    if a is not None and (b or 0) < a:
        changes.append({"level": "위험", "item": "근저당", "text": f"근저당이 {money(b)}에서 {money(a)}으로 늘었어요." if b
                        else f"처음 점검 때 없던 근저당 {money(a)}이 새로 생겼어요."})
    unknown = [name for key, name, _ in RECHECK_FIELDS if after.get(key) is None] + (["근저당"] if a is None else []) \
        + (["소유자"] if after.get("owner_same") is None else [])
    if changes:
        verdict, head = "위험", "잔금을 보내지 마세요. 중개사와 집주인에게 바로 알리고, 계약서의 '권리 설정 금지' 특약을 근거로 해결을 요구하세요."
    elif unknown:
        verdict, head = "확인 필요", "아직 확인하지 않은 칸이 있어요: " + ", ".join(unknown) + ". 다 확인한 뒤 보내세요."
    else:
        verdict, head = "안전", "처음 점검 때와 달라진 게 없어요. 등기부상 소유자 계좌로 잔금을 보내고 영수증을 받으세요."
    lines = [f"잔금 날 등기부 재점검: {verdict}", head] + [f"- [{c['level']}] {c['item']}: {c['text']}" for c in changes] + [DISCLAIMER]
    return {"ok": True, "verdict": verdict, "changes": changes, "unknown": unknown, "headline": head, "display_text": "\n".join(lines)}
