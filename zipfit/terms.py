"""3단계 계약서: 상황에 맞는 특약 문구와 계약서 확인 목록.

기본 특약(권리 설정 금지, 체납 세금, 보증금 반환, 옵션 수리)은 항상 넣고,
학생 상황(중도 퇴실, 학기 단위, 부모님 송금 등)과 점검 결과에 따라 문구를 더한다.
"""
from __future__ import annotations

from typing import Any


def eul(word: str) -> str:
    """끝 글자 받침에 맞춰 목적격 조사를 붙인다: '도배' → '도배를', '곰팡이 제거' → '곰팡이 제거를', '전기' → '전기를'.
    끝이 한글이 아니면(○○ 등) '을(를)'."""
    last = word.rstrip()[-1:] if word.strip() else ""
    if not ("가" <= last <= "힣"):
        return f"{word}을(를)"
    return f"{word}{'을' if (ord(last) - 0xAC00) % 28 else '를'}"


def special_terms(*, has_mortgage: bool, early_leave_possible: bool, short_term_months: int | None,
                  move_in_date: str | None, repairs: list[str] | None, options: list[str] | None,
                  maintenance_items: str | None, maintenance_fee: int | None, parent_pays_deposit: bool,
                  loan_planned: bool, illegal_or_neighborhood_use: bool, pets: bool) -> dict[str, Any]:
    terms: list[dict[str, str]] = []

    def add(tag: str, text: str) -> None:
        terms.append({"tag": tag, "text": text})

    add("권리 설정 금지", "임대인은 잔금 지급일 다음 날까지 이 주택에 저당권 등 어떠한 권리도 새로 설정하지 않는다. "
        "이를 어기면 임차인은 계약을 해제할 수 있고, 임대인은 받은 돈 전액을 즉시 돌려주며 손해를 배상한다.")
    add("체납 세금", "임대인은 계약일 현재 국세·지방세 체납이 없음을 확인한다. 잔금 전에 체납 사실이 확인되면 "
        "임차인은 계약을 해제할 수 있고, 임대인은 받은 돈 전액을 돌려준다.")
    add("보증금 반환", "임대차가 끝나면 임대인은 임차인이 집을 비우는 날 보증금을 돌려준다. "
        "새 임차인이 들어오지 않았다는 이유로 반환을 미루지 않는다.")
    if has_mortgage:
        add("근저당 처리", "임대인은 잔금 지급과 동시에 을구의 근저당권(채권최고액 ○○만원)을 말소(또는 ○○만원으로 감액)하고, "
            "그 등기 서류를 임차인에게 보여 준다.")
    opt = ", ".join(options) if options else "기본 옵션"
    add("옵션 수리", f"계약 당시 있는 옵션({opt})이 자연스럽게 낡거나 고장 나면 임대인이 수리하거나 교체한다. "
        "임차인의 잘못으로 망가진 경우만 임차인이 부담한다.")
    if repairs:
        add("입주 전 수리", f"임대인은 입주일 전까지 {eul(', '.join(repairs))} 마친다. 마치지 못하면 임차인은 입주일을 미루거나 "
            "수리비를 월세에서 뺄 수 있다.")
    add("입주 상태 기록", "입주일에 양측은 집 상태(벽지·바닥·옵션)를 사진으로 남기고, 퇴실 때 원상복구는 이 사진을 기준으로 한다. "
        "자연스럽게 낡은 부분은 원상복구 대상이 아니다.")
    if maintenance_items or maintenance_fee is not None:
        fee = f"월 {maintenance_fee}만원" if maintenance_fee is not None else "관리비"
        inc = maintenance_items or "○○, ○○"
        add("관리비", f"관리비는 {fee}이며 {eul(inc)} 포함한다. 관리비를 올릴 때는 1개월 전에 알리고 내역을 보여 준다.")
    if early_leave_possible:
        add("중도 퇴실", "임차인이 계약 기간 중 나가야 하면 1개월 전에 알리고, 새 임차인이 계약하면 그 날 보증금을 돌려준다. "
            "이때 새 임차인 중개보수는 ○○(임대인/임차인)이 부담한다.")
    if short_term_months and short_term_months < 24:
        add("계약 기간", f"계약 기간은 {short_term_months}개월로 한다(임차인은 주택임대차보호법에 따라 2년 거주를 주장할 수 있다).")
    if parent_pays_deposit:
        add("송금 계좌", "보증금과 월세는 등기부상 소유자 명의 계좌(은행 ○○ / 예금주 ○○○)로만 보낸다. "
            "임차인의 부모가 대신 보내도 임차인이 보낸 것으로 본다.")
    if loan_planned:
        add("대출 불가 시", "임차인의 전세(보증금) 대출이 임대인 쪽 사유(건물 용도·위반건축물·권리관계)로 나오지 않으면 "
            "계약은 없던 것으로 하고 임대인은 계약금을 돌려준다.")
    if illegal_or_neighborhood_use:
        add("건물 용도", "이 건물에 위반건축물·용도 문제로 행정처분이 생겨 살 수 없게 되면 임차인은 계약을 해지할 수 있고, "
            "임대인은 보증금을 즉시 돌려준다.")
    if pets:
        add("반려동물", "임차인은 반려동물(종류 ○○, ○마리)을 키울 수 있다. 반려동물로 생긴 훼손만 임차인이 원상복구한다.")
    if move_in_date:
        add("입주일", f"입주일은 {move_in_date}로 하고, 임대인 사정으로 늦어지면 늦어진 기간의 월세를 받지 않는다.")

    checklist = [
        "집주인 신분증 이름·생년월일이 등기부 소유자와 같은지",
        "대리인이면 위임장 + 인감증명서(발급 3개월 이내) + 대리인 신분증, 그리고 집주인과 통화",
        "계약서 주소(동·호수)가 등기부·건축물대장과 같은지",
        "보증금·월세·관리비·납부일·계약 기간이 계약서에 정확히 적혔는지",
        "중개대상물 확인·설명서를 받고 서명했는지",
        "중개사 등록번호와 공제증서(보험) 사본을 받았는지",
        "특약이 계약서에 그대로 들어갔는지, 양쪽 서명·날인이 있는지",
    ]
    lines = ["계약서에 넣을 특약이에요. ○○는 실제 내용으로 바꿔 넣으세요."]
    for i, t in enumerate(terms, 1):
        lines.append(f"{i}. [{t['tag']}] {t['text']}")
    lines.append("")
    lines.append("계약서 쓰는 날 확인할 것")
    lines += [f"- {c}" for c in checklist]
    return {"ok": True, "terms": terms, "checklist": checklist, "display_text": "\n".join(lines)}
