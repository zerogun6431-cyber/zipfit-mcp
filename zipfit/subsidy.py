"""주거 지원 제도 자격 확인과 지원 뒤 실제 부담 계산.

제도 정보는 PROGRAMS에 모아 두었다. 공고가 바뀌면 이 표만 고치면 된다(확인일 as_of).
"""
from __future__ import annotations

from typing import Any

AS_OF = "2026-12-06"

PROGRAMS = {
    "청년월세(국토교통부)": {
        "amount": 20, "months": 24, "where": "복지로(bokjiro.go.kr) 또는 주민센터 · 문의 1599-0001",
        "period": "2026년 신규 접수는 5/29에 마감됐고 매년 새로 모집해요. 2027년 모집 공고를 확인하세요.",
        "summary": "만 19~34세, 부모와 따로 사는 무주택 청년. 원가구(30세 미만 미혼이면 부모 포함) 소득 기준중위 100% 이하, 청년 가구 60% 이하. 월세 실제 낸 만큼 월 최대 20만원, 최대 24개월(생애 1회).",
    },
    "청년월세(서울시)": {
        "amount": 20, "months": 12, "where": "서울주거포털(housing.seoul.go.kr) · 문의 1833-2030",
        "period": "2026년 접수는 5/6~5/19에 끝났어요. 2027년 공고를 확인하세요.",
        "summary": "서울 거주 만 19~39세 무주택 청년. 보증금 8천만원 이하, 월세 60만원 이하, 가구소득 기준중위 48% 초과~150% 이하. 월 최대 20만원, 12개월. 국토교통부 청년월세 등 비슷한 지원과 함께 받을 수 없어요.",
    },
    "주거안정장학금(한국장학재단)": {
        "amount": 20, "months": None, "where": "한국장학재단(kosaf.go.kr) · 문의 1599-2000",
        "period": "학기마다 1차·2차로 신청해요(보통 1차 11~12월, 2차 2~3월). 2027학년도 1학기 공지를 확인하세요.",
        "summary": "기초생활수급·차상위 대학생이 부모님 집에서 먼 대학에 다닐 때 주거비를 월 최대 20만원 실비로 지원(정규 학기만, 참여 대학 291곳).",
    },
}

# 2026학년도 학자금 지원구간 → 기준중위소득 % 상한
BRACKET_TO_PCT = {1: 30, 2: 50, 3: 70, 4: 90, 5: 100, 6: 130, 7: 150, 8: 200, 9: 300, 10: 10_000}


def _status(oks: list[bool | None]) -> str:
    if any(o is False for o in oks):
        return "해당 안 됨"
    if all(o is True for o in oks):
        return "해당 가능"
    return "확인 필요"


def check(*, age: int | None, lives_apart_from_parents: bool | None, owns_home: bool | None,
          parent_income_pct: int | None, aid_bracket: int | None, basic_or_near_poor: bool | None,
          own_income_pct: int | None, hometown_far: bool | None, lives_in_seoul: bool | None,
          deposit: int | None, monthly_rent: int | None, maint: int | None) -> dict[str, Any]:
    if parent_income_pct is None and aid_bracket is not None:
        parent_income_pct = BRACKET_TO_PCT.get(aid_bracket)
    if basic_or_near_poor:
        parent_income_pct = min(parent_income_pct or 50, 50)
    no_home = None if owns_home is None else not owns_home
    results, ask = [], []

    def need(cond: bool | None, q: str) -> bool | None:
        if cond is None:
            ask.append(q)
        return cond

    # 국토교통부 청년월세
    c1 = [
        need(None if age is None else 19 <= age <= 34, "나이(만)"),
        need(lives_apart_from_parents, "부모님과 따로 사는지"),
        need(no_home, "본인 명의 집이 없는지"),
        need(None if parent_income_pct is None else parent_income_pct <= 100, "부모님 포함 가구 소득(학자금 지원구간 또는 기준중위소득 %)"),
        need(None if own_income_pct is None else own_income_pct <= 60, "본인 소득(아르바이트 등, 기준중위 60% 이하인지)"),
    ]
    # 서울시 청년월세
    c2 = [
        need(lives_in_seoul, "서울에 전입하는지"),
        None if age is None else 19 <= age <= 39,
        no_home,
        None if deposit is None else deposit <= 8000,
        None if monthly_rent is None else monthly_rent <= 60,
        None if own_income_pct is None else 48 < own_income_pct <= 150,
    ]
    # 주거안정장학금
    c3 = [
        need(basic_or_near_poor, "기초생활수급·차상위 해당 여부"),
        need(hometown_far, "부모님 집이 학교에서 먼지(원거리)"),
        None if age is None else age <= 39,
    ]
    for name, conds in (("청년월세(국토교통부)", c1), ("청년월세(서울시)", c2), ("주거안정장학금(한국장학재단)", c3)):
        p = PROGRAMS[name]
        st = _status(conds)
        amt = min(p["amount"], monthly_rent) if monthly_rent is not None else p["amount"]
        results.append({"program": name, "status": st, "monthly_manwon": amt if st != "해당 안 됨" else 0,
                        "summary": p["summary"], "period": p["period"], "where": p["where"]})

    # 국토부·서울시 청년월세는 함께 받을 수 없으므로 하나만 반영
    best = max((r for r in results if r["status"] == "해당 가능"), key=lambda r: r["monthly_manwon"], default=None)
    burden = None
    if monthly_rent is not None:
        base = monthly_rent + (maint or 0)
        burden = {"before": base, "after": base - (best["monthly_manwon"] if best else 0),
                  "applied": best["program"] if best else None}

    lines = ["받을 수 있는 주거 지원을 확인했어요."]
    for r in results:
        lines.append(f"- {r['program']}: {r['status']}" + (f" (월 최대 {r['monthly_manwon']}만원)" if r["status"] != "해당 안 됨" else ""))
        if r["status"] != "해당 안 됨":
            lines.append(f"  {r['period']} 신청: {r['where']}")
    if burden and burden["applied"]:
        lines.append(f"지원을 받으면 매달 {burden['before']}만원 → {burden['after']}만원 ({burden['applied']} 기준, 다른 제도와 겹치는지 기관에 확인)")
    uniq = list(dict.fromkeys(ask))
    if uniq:
        lines.append("정확히 보려면 알려 주세요: " + ", ".join(uniq[:4]))
    lines.append(f"(제도 정보 {AS_OF} 확인 기준 · 공고마다 조건이 바뀔 수 있어요)")
    return {"ok": True, "as_of": AS_OF, "programs": results, "monthly_burden_manwon": burden,
            "missing_info": uniq, "display_text": "\n".join(lines)}
