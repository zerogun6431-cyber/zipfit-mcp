"""집핏 매물 데이터 불러오기.

우선순위
1. data/rooms.json 이 있으면 그 파일을 쓴다(팀이 DB 스냅샷을 넣어 두는 경우, 결과가 완전히 고정됨).
2. 없으면 집핏 웹 데모의 공개 API(ROOMS_API_URL, 기본 https://zipfit-sigma.vercel.app/api/rooms)에서
   전체 핀 목록을 받은 뒤 상세를 10개씩 나눠 받아 메모리에 6시간 캐시한다.

API 형식(웹 데모 기준)
- GET /api/rooms              → {"pins": [{id, lat, lng, deal, deposit, rent, dong}, ...]}
- GET /api/rooms?ids=L001,... → {"rooms": [{ok, 매물ID, 동, 구조, 가격, 월_고정비_만원, ...}]}  (한 번에 10개)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

ROOMS_API_URL = os.environ.get("ROOMS_API_URL", "https://zipfit-sigma.vercel.app/api/rooms")
SNAPSHOT_PATH = Path(os.environ.get("ROOMS_SNAPSHOT", Path(__file__).resolve().parent.parent / "data" / "rooms.json"))
CACHE_TTL_SEC = int(os.environ.get("ROOMS_CACHE_TTL_SEC", str(6 * 3600)))
DETAIL_BATCH = 10
FACILITY_KINDS = ["편의점", "카페", "약국", "버스정류장", "세탁소", "대형마트", "지하철역"]


class RoomsUnavailable(RuntimeError):
    pass


@dataclass
class Room:
    id: str
    dong: str
    structure: str
    deal: str                      # 월세 / 전세
    deposit: int                   # 만원
    rent: int                      # 만원 (전세는 0)
    maint: int | None              # 관리비 만원, 모르면 None
    monthly_fixed: int             # 월세 + 관리비(만원). 관리비를 모르면 월세만
    price_text: str
    area_text: str
    pyeong: float | None
    floor_text: str
    semi_basement: bool
    rooftop: bool
    move_in_text: str
    move_in_date: date | None      # None = 즉시 또는 날짜 정보 없음
    move_in_note: str | None
    options: list[str]
    lat: float
    lng: float
    bathrooms: int | None
    parking: bool | None
    maint_includes: str | None
    maint_excludes: str | None
    stations: list[str]
    facilities: dict[str, int]
    sinchon_walk_min: int | None
    registered: date | None
    data_date: date | None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def structure_short(self) -> str:
        return self.structure.replace(" 원룸", "") if self.structure else ""

    @property
    def title(self) -> str:
        return f"{self.dong} {self.structure}".strip()


_NUM = r"([\d,]+(?:\.\d+)?)"


def _num(s: str | None) -> float | None:
    if s is None:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def parse_price(text: str) -> tuple[str, int, int, int | None]:
    """가격 문자열 → (거래 유형, 보증금, 월세, 관리비). 단위 만원."""
    t = text or ""
    maint = None
    m = re.search(r"관리비\s*" + _NUM, t)
    if m:
        maint = int(round(_num(m.group(1)) or 0))
    m = re.search(r"전세\s*" + _NUM, t)
    if m and "월세" not in t:
        return "전세", int(round(_num(m.group(1)) or 0)), 0, maint
    dep = re.search(r"보증금\s*" + _NUM, t)
    rent = re.search(r"월세\s*" + _NUM, t)
    return ("월세", int(round(_num(dep.group(1)) or 0)) if dep else 0,
            int(round(_num(rent.group(1)) or 0)) if rent else 0, maint)


def _parse_date(text: str | None) -> date | None:
    if not text:
        return None
    m = re.search(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{4})[-.](\d{1,2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), 1)
        except ValueError:
            return None
    return None


def _pyeong(area: str | None) -> float | None:
    if not area:
        return None
    m = re.search(r"\(\s*" + _NUM + r"\s*평", area)
    if m:
        return _num(m.group(1))
    m = re.search(_NUM + r"\s*㎡", area)
    if m and _num(m.group(1)):
        return round((_num(m.group(1)) or 0) / 3.3058, 1)
    return None


def room_from_api(d: dict[str, Any]) -> Room:
    deal, deposit, rent, maint = parse_price(d.get("가격", ""))
    fixed = d.get("월_고정비_만원")
    if not isinstance(fixed, (int, float)):
        fixed = rent + (maint or 0)
    floor = d.get("층") or ""
    mi_text = d.get("입주") or ""
    def _opt_str(v: Any) -> str | None:
        return None if v in (None, "", "정보 없음") else str(v)
    return Room(
        id=str(d.get("매물ID")), dong=d.get("동") or "", structure=d.get("구조") or "원룸",
        deal=deal, deposit=deposit, rent=rent, maint=maint, monthly_fixed=int(round(fixed)),
        price_text=d.get("가격") or "", area_text=d.get("면적") or "", pyeong=_pyeong(d.get("면적")),
        floor_text=floor, semi_basement=bool(d.get("반지하")) or floor.startswith("반지하"),
        rooftop=bool(d.get("옥탑")) or floor.startswith("옥탑"),
        move_in_text=mi_text, move_in_date=None if "즉시" in mi_text else _parse_date(mi_text),
        move_in_note=d.get("입주_메모"), options=list(d.get("옵션") or []),
        lat=float(d.get("위도")), lng=float(d.get("경도")),
        bathrooms=d.get("욕실"), parking=d.get("주차"),
        maint_includes=_opt_str(d.get("관리비_포함")), maint_excludes=_opt_str(d.get("관리비_미포함")),
        stations=list(d.get("인근역") or []),
        facilities={k: int(v) for k, v in (d.get("주변시설_도보분") or {}).items() if v is not None},
        sinchon_walk_min=d.get("신촌역_도보_분"),
        registered=_parse_date(d.get("등록일")), data_date=_parse_date(d.get("데이터_기준일")), raw=d,
    )


def _get_json(url: str, timeout: float = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "zipfit-mcp/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (고정된 공개 API)
        return json.loads(r.read().decode("utf-8"))


class RoomStore:
    def __init__(self, api_url: str = ROOMS_API_URL, snapshot: Path = SNAPSHOT_PATH, ttl: int = CACHE_TTL_SEC):
        self.api_url, self.snapshot, self.ttl = api_url, snapshot, ttl
        self._rooms: list[Room] | None = None
        self._loaded_at = 0.0
        self._lock: asyncio.Lock | None = None
        self._lock_loop = None
        self.source = "none"
        self.last_error: str | None = None

    def load_list(self, rows: list[dict[str, Any]], source: str) -> None:
        rooms = [room_from_api(r) for r in rows if r.get("ok", True) and r.get("매물ID")]
        rooms.sort(key=lambda r: r.id)
        self._rooms, self._loaded_at, self.source = rooms, time.time(), source

    async def _fetch_api(self) -> list[dict[str, Any]]:
        pins = (await asyncio.to_thread(_get_json, self.api_url)).get("pins", [])
        ids = [p["id"] for p in pins if p.get("id")]
        sem = asyncio.Semaphore(5)

        async def batch(chunk: list[str]) -> list[dict[str, Any]]:
            url = self.api_url + ("&" if "?" in self.api_url else "?") + "ids=" + urllib.parse.quote(",".join(chunk))
            async with sem:
                return (await asyncio.to_thread(_get_json, url)).get("rooms", [])

        parts = await asyncio.gather(*(batch(ids[i:i + DETAIL_BATCH]) for i in range(0, len(ids), DETAIL_BATCH)))
        return [r for p in parts for r in p]

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._lock_loop is not loop:  # 서버리스에서 이벤트 루프가 바뀌는 경우 대비
            self._lock, self._lock_loop = asyncio.Lock(), loop
        return self._lock

    async def all(self) -> list[Room]:
        if self._rooms is not None and (self.source == "snapshot" or time.time() - self._loaded_at < self.ttl):
            return self._rooms
        async with self._get_lock():
            if self._rooms is not None and (self.source == "snapshot" or time.time() - self._loaded_at < self.ttl):
                return self._rooms
            if self.snapshot.exists():
                data = json.loads(self.snapshot.read_text(encoding="utf-8"))
                self.load_list(data.get("rooms", data) if isinstance(data, dict) else data, "snapshot")
                return self._rooms or []
            try:
                self.load_list(await self._fetch_api(), "api")
                self.last_error = None
            except Exception as e:  # noqa: BLE001
                self.last_error = f"{type(e).__name__}: {e}"
                if self._rooms is None:
                    raise RoomsUnavailable("매물 데이터를 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.") from e
            return self._rooms or []

    async def get(self, room_id: str) -> Room | None:
        rid = room_id.strip().upper()
        for r in await self.all():
            if r.id.upper() == rid:
                return r
        return None
