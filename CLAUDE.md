# 집핏 ZipFit — 작업 안내 (Claude Code용)

대학생·학부모의 자취방 계약을 돕는 AI 에이전트. 2026 Be My Agent 공모전(카카오 주관) 출품작.
**작품 제출 마감: 2026-12-11(금) 15:00** (기획서 PDF + 시연 영상 5분 이내 + 운영 엔드포인트). 심사위원이 운영 엔드포인트를 직접 실행해 평가(재실행 일관성 30점).

## 구조
```
사용자(학생·학부모) ─ 카카오톡(미연결, kakao_relay/) 또는 빌더 Playground
        │
Be My Agent 빌더 Agent '집핏 ZipFit' (slug zipfit, 변경 불가)
  채팅 입력 → 에이전트(claude-sonnet-5-5, 지시문=builder/system_prompt.md, 현재 날짜 도구) + 세션 컨텍스트 → 채팅 출력
        │ MCP 도구 노드(도구 모드) → 외부 MCP '집핏 도구 Vercel'
        ▼
이 저장소의 MCP 서버 — https://zipfit-mcp.vercel.app/mcp  (main에 push하면 Vercel이 자동 재배포)
  ├─ 매물: data/rooms.json 494개 (매물 DB 엑셀 → tools/convert_db.py, 번호 = 엑셀 행 순서 L001~L494)
  ├─ 웹: /app 지도(KAKAO_JS_KEY)·매물 카드·채팅(간단 모드, 도구 직접 호출), /api/rooms 매물 API,
  │       /card?d= 부모님 확인 카드(precheck_contract 결과의 parent_link, 카톡 공유)
  ├─ 카카오맵 REST (KAKAO_REST_API_KEY): 도보·대중교통 실제 경로, 키워드·주소 검색
  ├─ 공공데이터포털 (DATA_GO_KR_KEY): 건축HUB 건축물대장, 전월세 실거래(연립다세대·단독다가구·오피스텔)
  └─ 규칙·제도 표: 코드에 내장(최우선변제 표, 특약, 일정 규칙, 청년월세·주거안정장학금)
```
키가 없으면 각 기능은 추정값·안내 문구로 동작한다. 연결 상태: `GET /healthz` → `integrations`.

## 도구 8개 (server.py)
| 단계 | 도구 | 파일 |
|---|---|---|
| 1 방 찾기 | `search_rooms`, `get_room` | zipfit/search.py, places.py, nearby.py(시설 종류 '헬스장' 등), kakao.py |
| 1·2 가격 | `compare_market_price` | zipfit/market.py, public_data.py |
| 2 계약 전 점검 + 부모님 카드 | `precheck_contract` (address 주면 건축물대장 자동 조회) | zipfit/precheck.py |
| 3 계약서 | `draft_special_terms` | zipfit/terms.py |
| 4 계약 후 | `plan_after_contract`, `check_housing_support` | zipfit/schedule.py, subsidy.py |
| 전 단계 문서 | `write_document` (방 비교·중개사 문의·가격 조정·서류 요청·계약 요약·수리 요청·퇴실 통보·보증금 반환) | zipfit/documents.py |

- `zipfit/simple_mcp.py`: Vercel(서버리스)용 무상태 JSON-RPC 처리기. `VERCEL` 또는 `ZIPFIT_SIMPLE_MCP` 환경 변수가 있으면 사용, 아니면 공식 SDK의 streamable HTTP.
- `zipfit/landing.py`: 첫 화면(/) 소개·상태·방 찾기 체험 페이지.
- `zipfit/webapp.py`: /app 지도 웹과 /api/rooms. 예전 웹 데모(zipfit-sigma.vercel.app)를 대신한다.
- `zipfit/webapp_v2.py`: /v2 개편안 시안(인터페이스만). 확정 전 탐색(조건·시세/주의 배지·부모님 점검사항·맞춤 중개사 문의·비교표) / 확정 후 4단계 진행(방 보러 가기·서류 확인·계약·잔금·전입신고, 체크리스트·D-day·단계별 문서). 범위는 계약을 무사히 마치는 것까지(거주·퇴실은 다루지 않음). 기존 도구를 /mcp로 부르고, 맞춤 문의 질문 고르기·부모님 점검사항 구성은 아직 JS에 있음(확정되면 도구로 옮길 것). 진행 상태는 브라우저 localStorage에만 저장.
- `zipfit/contract_flow.py` + `POST /api/v2/check`(웹 /v2 전용, MCP 도구 아님): kind=registry(등기체크: precheck 결과를 소유권·집주인·담보와 보증금·건물 묶음으로, 사유 코드·다음 행동, 가처분·가등기·임차권등기·신분증·확정일자 부여현황 추가, 모르는 값은 '없음'으로 안 봄, 위험 시 보호 문구 교체) / contract(계약똑똑: 임대인=소유자, 주소, 계약금+잔금=보증금, 날짜, 예금주, 필수 특약 누락, 불리한 문구 → 수정 요청 문장) / recheck(잔금 날 등기부 재점검). 확정되면 precheck_contract 확장·check_contract 도구로 옮긴다.
- `zipfit/lab.py` + `GET /lab`, `POST /api/lab/chat`, `GET /api/lab/tools?mcp=dev|hosted`: 지시문 시험장. 빌더 '집핏'과 같은 구조(claude-sonnet-5-5 + 붙여 넣은 지시문 + MCP 도구, 이전 턴은 글만 넘김)를 빌더 밖에서 돌린다. 지시문은 저장소에 두지 않고 브라우저에만. MCP 주소는 zipfit-dev(zipfit-sigma)·hosted zipfit 두 개만. 환경 변수 ANTHROPIC_API_KEY·LAB_PASSCODE(없으면 /api/lab/chat 닫힘). '새 대화로 3번'으로 재실행 일관성 비교.
- `zipfit/share.py`: 부모님 확인 카드 링크. 점검 인자(주소 제외)를 base64 토큰으로 담고, /card가 같은 값으로 점검을 다시 계산해 보여 준다. 카톡 공유는 /app과 /card의 "카톡으로 보내기" 버튼: Kakao.Share(텍스트 200자) → 없으면 공유 시트·복사. 카카오 콘솔 [제품 링크 관리] > [웹 도메인]에 사이트 주소 등록 필요.
- `zipfit/diagnose.py`: `/healthz?check=1` 키 연결 점검(실제 API를 한 번씩 호출, 30초에 1회).
- `tools/convert_db.py`: 매물 DB 엑셀 → data/rooms.json. 출처 링크·출처 ID·중개사 이름·전화번호·주소는 옮기지 않는다. 엑셀 원본은 커밋 금지(.gitignore).
- `Dockerfile`: 빌더 자체 호스팅용(MCP Server 'zipfit-tools'). **빌더는 에이전트 MCP 도구를 빌더 밖 서버(Vercel 등)에 연결하는 것을 허용하지 않는다**(검수 경고: 'MCP Tools 노드가 플랫폼 밖 서버로 사용자 입력을 전송'). 그래서 MCP는 빌더 MCP Server(이 Dockerfile, 공식 SDK streamable HTTP `/mcp`, 포트 8000)로 옮기고, Vercel은 웹(/app, /card)만 맡는다. 빌더 MCP Server는 코드가 바뀌면 다시 빌드·릴리즈해야 반영된다(Vercel처럼 push 즉시 반영 아님).
- `kakao_relay/`: 카카오톡 오픈빌더 스킬 ↔ 빌더 운영 엔드포인트 중계 서버(이전 버전에서 가져옴, 아직 배포 안 함).

## 명령
```bash
pip install -r requirements.txt pytest
python -m pytest -q tests                                   # 반드시 통과시킨 뒤 push
ROOMS_SNAPSHOT=tests/fixture_rooms.json ZIPFIT_SIMPLE_MCP=1 python server.py   # http://localhost:8000
```
로컬 호출 예: `curl -s localhost:8000/mcp -H 'Content-Type: application/json' -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search_rooms","arguments":{"place":"연세대","max_monthly_manwon":70}}}'`

## 지켜야 할 것
- **결과는 결정적이어야 한다.** 같은 입력 → 같은 순위·문장(무작위 금지, 동점은 월 고정비·매물ID 순). 심사 '재실행 일관성' 항목.
- 도구 결과의 `display_text`는 카톡에 그대로 보여 줄 문장이다. 표·제목·굵게(**) 금지, 줄바꿈과 번호 목록만. 금액은 만원 단위, `money()`로 '1억 2,000만원' 형식.
- 카카오맵 API 응답은 저장·캐시 금지(정책). 요청마다 실시간 조회 후 버린다. 공공데이터 실거래는 12시간 메모리 캐시 가능.
- 제도·법 수치(청년월세, 최우선변제, 전월세 신고 기준)는 표에 모여 있다. 바꿀 땐 공식 출처로 확인하고 `AS_OF`를 갱신.
- API 키를 코드·커밋·로그에 넣지 않는다. Vercel 환경 변수로만.
- 직방 등 외부 사이트를 크롤링하지 않는다(약관 위반 위험). 매물은 `data/rooms.json` 스냅샷.
- main에 push하면 바로 실서비스(빌더가 쓰는 주소)에 반영된다. 테스트 통과 후 push.
- 도구 이름·인자를 바꾸면 빌더의 MCP 도구 노드 도구 목록을 새로고침해야 한다(빌더 편집기에서 MCP 도구 노드의 도구 모드를 껐다 켜거나, 사용자에게 요청).

## 남은 일 (우선순위 순)
1. ~~**키 연결 검증**~~(완료, 다시 볼 땐 `/healthz?check=1`): Vercel에 `KAKAO_REST_API_KEY`, `DATA_GO_KR_KEY`(공공데이터포털 일반 인증키 Decoding)가 들어가면 `/healthz`의 integrations가 true인지, 실제 응답 형식이 코드 파싱과 맞는지 확인하고 고친다.
   - 카카오: 2026-12-07 실제 REST 키로 4종 모두 호출·파싱 확인 완료(Vercel에 키만 넣으면 됨). `/v2/routing/walk`(route.properties.totalTime 초), `/v2/routing/publictraffic`(routes[].properties.totalTime·transfers·fare.value), `/v2/local/search/address.json`(documents[].address.b_code 등)
   - 공공데이터: 2026-12-07 Vercel 실제 키로 건축물대장·실거래 3종 호출·파싱 확인 완료. `BldRgstHubService/getBrTitleInfo`(_type=json), `RTMSDataSvcRHRent|SHRent|OffiRent`(XML, 필드명 deposit/monthlyRent/excluUseAr|totalFloorAr/umdNm)
   - 건축HUB는 가끔 503 `SERVICETIMEOUT_ERROR`(JSON 본문)·빈 응답을 준다 → public_data._fetch가 최대 3번 재시도, 건축물대장 12시간 캐시.
2. **빌더 Playground 시나리오 재확인**: 연세대 추천(실제 경로 시간 표시) → "L021 가격 괜찮아?"(시세 비교) → 주소 넣은 계약 전 점검 → 특약·일정. Playground는 실행마다 기억이 없음.
3. **MCP를 빌더 MCP Server로 전환**(최우선): 리소스 → MCP Server → Git 저장소(main, Dockerfile, 포트 8000), 시크릿 `KAKAO_REST_API_KEY`·`DATA_GO_KR_KEY`, 환경 변수 `PUBLIC_BASE_URL=https://zipfit-mcp.vercel.app`(부모님 카드 링크) → 릴리즈·검수 → 에이전트 MCP 도구 카드를 이 서버로 바꾸고 도구 목록 새로고침.
   바깥 API(카카오·공공데이터)가 막혀 있으면 1분씩 건너뛰고 추정값으로 답한다(kakao._down_until, public_data.Unreachable).
   - 진행(2026-12-07): 빌더 워크스페이스 'agent'의 MCP Server '집핏 ZipFit 도구'(slug `zipfit-tools`, Git 소스 빌드)에 환경 변수·시크릿 저장. 릴리즈 1.0.0은 첫 커밋 0fbbc93(도구 6개, 매물 웹 API)이라 쓰지 않음.
     main 1266062로 릴리즈 **1.1.0**(도구 7개), main cb449a6로 **1.2.0**(도구 8개, write_document 추가) 생성(둘 다 1 vCPU·2GB×1) → 둘 다 검수 중.
     남은 것: 1.2.0 검수 통과 → '배포하기'(1.1.0만 먼저 통과하면 1.1.0을 먼저 배포해도 됨) → 에이전트 MCP 도구 노드를 '집핏 도구 Vercel'(외부 연결)에서 `zipfit-tools`로 바꾸고 도구 8개 확인.
   - 빌더 화면 메모: 릴리즈 생성 화면의 추가 옵션(환경 변수·시크릿)은 서버 설정을 자동으로 채우지 않는다 → 릴리즈마다 다시 입력해야 릴리즈 상세 '설정'에 들어간다. 시크릿 값은 사람이 입력. 양식 칸은 실제 키 입력으로 채울 것(브라우저 도구로 값만 넣으면 화면엔 보여도 '생성'을 눌렀을 때 요청이 나가지 않음). 검수 중인 릴리즈가 있어도 새 릴리즈는 만들 수 있다. 실행 이미지 취약점 검사에서 Critical이 1건이라도 있으면 통과 못 함(1.0.0: Critical 0·High 59, python:3.13-slim).
4. **빌더 Agent 릴리즈 생성**(운영자 보안 검수, 기간 미정·알림 없음) → 검수 완료 후 '배포하기' → 운영 엔드포인트 `https://zipfit.agent.be-myagent.ai/agent/v1/run`에 X-Session-Id로 이어지는 대화 확인. 마감 전에 여유 있게.
5. (선택) 카카오톡 연결: `kakao_relay/`를 공개 HTTPS에 배포하고 오픈빌더 스킬로 등록.
6. 기획서 PDF·시연 영상(코드 밖 작업).
