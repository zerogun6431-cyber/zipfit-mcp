"""집핏 매물 DB 엑셀(매물목록 시트) → data/rooms.json 변환.

사용: pip install openpyxl && python tools/convert_db.py <DB.xlsx> [data/rooms.json]

- 매물 번호는 시트의 행 순서대로 L001, L002, … (예전 웹 데모와 같은 번호 체계: 21번째 행 = L021)
- 공개 사이트(/api/rooms)로 그대로 나가므로 필요한 항목만 옮긴다.
  출처 링크·출처 매물/중개사 ID, 중개사무소·공인중개사 이름·전화번호, 도로명·지번 주소는 넣지 않는다.
- 같은 파일이면 결과가 항상 같다(정렬·형식 고정).
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from zipfit.places import walk_minutes  # noqa: E402

FACILITIES = ["편의점", "카페", "약국", "버스정류장", "세탁소", "대형마트", "지하철역"]
PAREN_FLOORS = {"옥탑방", "반지하"}


def _s(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _num(v: Any) -> float | None:
    s = _s(v)
    if s is None:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _int(v: Any) -> int | None:
    n = _num(v)
    return None if n is None else int(round(n))


def _yn(v: Any) -> bool | None:
    s = (_s(v) or "").upper()
    return True if s in ("Y", "TRUE", "1") else False if s in ("N", "FALSE", "0") else None


def _day(v: Any) -> str | None:
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    s = _s(v)
    return s[:10] if s and len(s) >= 10 and s[4] == "-" else s


def _list(v: Any) -> list[str]:
    return [x.strip() for x in (_s(v) or "").split(",") if x.strip()]


def _fmt(n: float) -> str:
    return f"{int(n):,}" if float(n).is_integer() else f"{n:g}"


def price_text(deal: str, dep: float, rent: float, maint: float | None) -> str:
    parts = [f"전세 {_fmt(dep)}"] if deal == "전세" else [f"보증금 {_fmt(dep)}", f"월세 {_fmt(rent)}"]
    if maint is not None:
        parts.append(f"관리비 {_fmt(maint)}")
    return " / ".join(parts) + " (만원)"


def area_text(area: float | None, pyeong: float | None) -> str:
    if area is None:
        return f"{pyeong:g}평" if pyeong else ""
    if not pyeong:
        pyeong = round(area / 3.3058, 1)
    return f"{area:g}㎡({pyeong:g}평)"


def floor_text(floor: str | None, total: int | None) -> str:
    f = floor or "정보 없음"
    return f"{f}/{total}층" if total else f


def convert_row(i: int, r: dict[str, Any]) -> dict[str, Any]:
    deal = _s(r.get("거래유형")) or "월세"
    dep, rent, maint = _num(r.get("보증금(만원)")) or 0, _num(r.get("월세(만원)")) or 0, _num(r.get("관리비(만원)"))
    fixed = _num(r.get("월 고정비(만원)"))
    if fixed is None:
        fixed = rent + (maint or 0)
    sinchon_m = _num(r.get("신촌역 직선거리(m)"))
    return {
        "ok": True,
        "매물ID": f"L{i:03d}",
        "구": _s(r.get("구")),
        "동": _s(r.get("동")),
        "매물유형": _s(r.get("매물 유형")),
        "구조": _s(r.get("구조")) or "원룸",
        "가격": price_text(deal, dep, rent, maint),
        "월_고정비_만원": int(round(fixed)),
        "면적": area_text(_num(r.get("전용면적(m²)")) or _num(r.get("계약면적(m²)")), _num(r.get("평수"))),
        "층": floor_text(_s(r.get("층")), _int(r.get("건물 층수"))),
        "입주": _s(r.get("입주 가능")) or "정보 없음",
        "입주_메모": _s(r.get("입주 메모")),
        "반지하": bool(_yn(r.get("반지하"))),
        "옥탑": bool(_yn(r.get("옥탑"))),
        "옵션": _list(r.get("옵션")),
        "위도": _num(r.get("위도")),
        "경도": _num(r.get("경도")),
        "방수": _int(r.get("방 수")),
        "욕실": _int(r.get("욕실 수")),
        "주차": _yn(r.get("주차")),
        "관리비_포함": _s(r.get("관리비 포함 항목")),
        "관리비_미포함": _s(r.get("관리비 미포함 항목")),
        "인근역": _list(r.get("인근 전철역")),
        "주변시설_도보분": {k: _int(r.get(f"{k}(도보 분)")) for k in FACILITIES},
        "신촌역_도보_분": walk_minutes(sinchon_m / 1000) if sinchon_m is not None else None,
        "등록일": _day(r.get("등록일(추정)")),
        "데이터_기준일": _day(r.get("collected_date")),
    }


def convert(xlsx: Path) -> list[dict[str, Any]]:
    import openpyxl
    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    ws = wb["매물목록"] if "매물목록" in wb.sheetnames else wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    head = [_s(h) for h in rows[0]]
    out, skipped = [], 0
    for i, values in enumerate(rows[1:], start=1):
        r = dict(zip(head, values))
        if _num(r.get("위도")) is None or _num(r.get("경도")) is None or not _s(r.get("동")):
            skipped += 1  # 번호는 행 순서를 그대로 유지(빈 번호가 생김)
            continue
        out.append(convert_row(i, r))
    if skipped:
        print(f"좌표·동이 없어 건너뛴 행: {skipped}", file=sys.stderr)
    return out


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data" / "rooms.json"
    rooms = convert(src)
    dst.write_text(json.dumps({"rooms": rooms}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rooms)}개 매물 → {dst}")


if __name__ == "__main__":
    main()
