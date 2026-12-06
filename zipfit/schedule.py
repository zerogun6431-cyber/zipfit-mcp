"""4단계 계약 후 처리: 날짜가 정해진 할 일을 일정으로 만들고 캘린더 링크를 붙인다.

- 전월세 신고: 보증금 6천만원 초과 또는 월세 30만원 초과면 계약일부터 30일 안(2025.6.1 이후 계약 과태료 대상)
- 전입신고·확정일자: 입주 당일(대항력은 다음 날 0시부터)
- 갱신·퇴실 의사: 만료 6개월~2개월 전 사이(주택임대차보호법 제6조), 알리지 않으면 같은 조건으로 묵시적 갱신
"""
from __future__ import annotations

import base64
import calendar
import json
import os
import urllib.parse
from datetime import date, timedelta
from typing import Any

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def gcal_link(title: str, day: date, details: str, rrule: str | None = None) -> str:
    q = {"action": "TEMPLATE", "text": title, "dates": f"{day:%Y%m%d}/{day + timedelta(days=1):%Y%m%d}",
         "details": details}
    if rrule:
        q["recur"] = "RRULE:" + rrule
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(q)


def ics_text(events: list[dict[str, Any]]) -> str:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ZipFit//KR", "CALSCALE:GREGORIAN"]
    for i, e in enumerate(events):
        d = date.fromisoformat(e["date"])
        out += ["BEGIN:VEVENT", f"UID:zipfit-{d:%Y%m%d}-{i}@zipfit", f"DTSTAMP:{d:%Y%m%d}T000000Z",
                f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
                f"SUMMARY:{esc(e['title'])}", f"DESCRIPTION:{esc(e['detail'])}"]
        if e.get("rrule"):
            out.append("RRULE:" + e["rrule"])
        out += ["BEGIN:VALARM", "TRIGGER:-PT12H", "ACTION:DISPLAY", f"DESCRIPTION:{esc(e['title'])}", "END:VALARM",
                "END:VEVENT"]
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


def encode_events(events: list[dict[str, Any]]) -> str:
    slim = [[e["date"], e["title"], e["detail"], e.get("rrule") or ""] for e in events]
    raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_events(token: str) -> list[dict[str, Any]]:
    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    return [{"date": a, "title": b, "detail": c, "rrule": d or None} for a, b, c, d in json.loads(raw.decode("utf-8"))]


def plan(*, move_in_date: str, contract_date: str | None, balance_date: str | None, months: int,
         deposit: int, monthly_rent: int, rent_pay_day: int | None, include_subsidy_check: bool,
         today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    try:
        mi = date.fromisoformat(move_in_date[:10])
    except ValueError:
        return {"ok": False, "error": "bad_date", "display_text": "입주일을 2027-02-20처럼 알려 주세요."}
    cd = date.fromisoformat(contract_date[:10]) if contract_date else None
    bd = date.fromisoformat(balance_date[:10]) if balance_date else mi
    end = add_months(mi, months) - timedelta(days=1)
    ev: list[dict[str, Any]] = []
    warn: list[str] = []

    report_needed = deposit > 6000 or monthly_rent > 30
    if report_needed:
        if cd:
            due = cd + timedelta(days=30)
            ev.append({"date": due.isoformat(), "title": "전월세 신고 마감",
                       "detail": "계약일부터 30일 안에 주민센터나 부동산거래관리시스템(rtms.molit.go.kr)에서 신고. "
                                 "계약서를 내면 확정일자도 함께 받아요. 입주일 전입신고 때 같이 해도 돼요(30일 안이면)."})
            if mi > due:
                warn.append(f"입주일({mi})이 신고 마감({due})보다 늦어요. 입주 전에 온라인으로 먼저 신고하세요.")
        else:
            warn.append("월세 30만원 초과(또는 보증금 6천만원 초과) 계약이라 계약일부터 30일 안에 전월세 신고가 필요해요. 계약일을 알려 주면 마감일을 넣어 드려요.")
    ev.append({"date": bd.isoformat(), "title": "잔금 날",
               "detail": "아침에 등기부를 다시 열람해 새 근저당·압류가 없는지 확인 → 등기부상 소유자 계좌로 송금 → 영수증 받기."})
    ev.append({"date": mi.isoformat(), "title": "입주: 전입신고 + 확정일자",
               "detail": "정부24 또는 주민센터에서 전입신고와 확정일자를 같은 날 받기(대항력은 다음 날 0시부터). "
                         "벽지·바닥·옵션·계량기(전기·가스·수도) 사진 남기기."})
    if include_subsidy_check:
        ev.append({"date": (mi + timedelta(days=3)).isoformat(), "title": "주거 지원금 자격 확인",
                   "detail": "청년월세 지원(국토교통부·서울시)과 주거안정장학금 신청 가능 여부 확인. 임대차계약서와 월세 이체 내역을 모아 두기."})
    if monthly_rent > 0:
        day = rent_pay_day or mi.day
        first = date(mi.year, mi.month, min(day, calendar.monthrange(mi.year, mi.month)[1]))
        if first <= mi:
            first = add_months(first, 1)
        ev.append({"date": first.isoformat(), "title": f"월세 {monthly_rent}만원 보내는 날",
                   "detail": "등기부상 소유자 계좌로 이체하고 이체 내역 보관(지원금 신청 때 필요).",
                   "rrule": f"FREQ=MONTHLY;BYMONTHDAY={day};COUNT={months}"})
    notice = add_months(end, -2) - timedelta(days=14)
    ev.append({"date": notice.isoformat(), "title": "재계약 또는 퇴실 의사 알리기",
               "detail": f"계약 만료({end}) 2개월 전({add_months(end, -2)})까지 집주인에게 문자로 알리기. "
                         "아무도 알리지 않으면 같은 조건으로 자동 연장돼요(이 경우 임차인은 언제든 해지 통보 가능, 3개월 뒤 효력)."})
    ev.append({"date": end.isoformat(), "title": "계약 만료: 보증금 돌려받기",
               "detail": "짐을 뺀 날 보증금 받기, 관리비·공과금 정산, 새 주소로 전입신고."})
    ev.sort(key=lambda e: e["date"])
    for e in ev:
        e["gcal_link"] = gcal_link(e["title"], date.fromisoformat(e["date"]), e["detail"], e.get("rrule"))
        e["past"] = date.fromisoformat(e["date"]) < today

    ics_link = f"{PUBLIC_BASE_URL}/ics?d={encode_events(ev)}" if PUBLIC_BASE_URL else None
    lines = [f"입주 {mi} · 계약 {months}개월(만료 {end}) 기준 일정이에요."]
    for e in ev:
        lines.append(f"- {e['date']} {e['title']}" + (" (지난 날짜)" if e["past"] else ""))
    lines += [f"※ {w}" for w in warn]
    if ics_link:
        lines += ["", f"캘린더에 한 번에 넣기: {ics_link}"]
    else:
        lines += ["", "일정마다 구글 캘린더 추가 링크가 있어요. 필요한 일정을 말하면 링크를 보내 드려요."]
    return {"ok": True, "contract_end": end.isoformat(), "events": ev, "warnings": warn,
            "ics_link": ics_link, "display_text": "\n".join(lines)}
