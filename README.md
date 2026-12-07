# 집핏 ZipFit MCP 서버

대학생·학부모의 자취방 계약 4단계를 Be My Agent 빌더의 Agent가 도구로 쓰도록 만든 MCP 서버입니다.

| 단계 | 도구 | 하는 일 |
|---|---|---|
| 1 방 찾기 | `search_rooms`, `get_room` | 신촌·홍대권 매물을 조건으로 거르고 정해진 점수식으로 순위, 집핏 지도 링크, 중개사 문의 메시지 |
| 2 계약 전 점검 | `precheck_contract` | 등기부·건축물대장 내용으로 안전/확인 필요/위험 판정, 최우선변제 해당 여부, 부모님 확인 카드 |
| 3 계약서 | `draft_special_terms` | 상황별 특약 문구와 계약서 확인 목록 |
| 4 계약 후 | `plan_after_contract`, `check_housing_support` | 전월세 신고·전입신고·월세·갱신 통보 일정과 캘린더 링크, 청년월세·주거안정장학금 자격과 지원 뒤 부담 |
| 전 단계 문서 | `write_document` | 방 비교 요약, 그 방에 맞춘 중개사 문의, 실거래 시세 근거 가격 조정, 계약 전 서류 요청, 계약 한 장 요약, 집주인에게 보낼 수리 요청·퇴실 통보·보증금 반환 문자 |

## 데이터
- 매물: `data/rooms.json`(494개, 매물 DB 엑셀을 `tools/convert_db.py`로 변환). 파일이 없을 때만 `ROOMS_API_URL`에서 받아 6시간 캐시
- 웹: `/app` 지도·매물 카드·채팅(간단 모드), `/api/rooms` 매물 API, `/card?d=…` 부모님 확인 카드(계약 전 점검 결과를 링크로 공유, 카톡 '부모님께 보내기')
- 제도 정보: `zipfit/subsidy.py`의 `PROGRAMS`(확인일 2026-12-06), 최우선변제 기준표는 `zipfit/precheck.py`

## 빌더 등록 (리소스 → MCP Server → Git 저장소)
- Git URL: 이 저장소, 브랜치 `main`, Dockerfile 경로 `Dockerfile`, 컨테이너 포트 `8000`
- 환경 변수(선택): `PUBLIC_BASE_URL`(부모님 카드 링크 주소, 예: `https://zipfit-mcp.vercel.app`), `ZIPFIT_WEB_URL`(지도 링크), `KAKAO_JS_KEY`(/app 지도·카톡 공유, 웹을 이 서버에서 띄울 때만), `ROOMS_API_URL`
- 빌더는 에이전트 MCP 도구를 빌더 밖 서버에 연결하는 것을 허용하지 않으므로, 에이전트는 이 MCP Server에 연결한다. Vercel 배포는 웹(/app, /card)용
- 시크릿(선택): `KAKAO_REST_API_KEY`, `DATA_GO_KR_KEY`, `MCP_AUTH_TOKEN`
- 상태 확인: `GET /healthz` → 매물 수와 데이터 출처

## 로컬 실행
```bash
pip install -r requirements.txt
ROOMS_SNAPSHOT=tests/fixture_rooms.json python server.py   # http://localhost:8000/mcp
python -m pytest -q tests
```

빌더 Agent 노드의 지시문은 `builder/system_prompt.md`에 있습니다.
