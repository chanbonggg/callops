# HTTP 요청과 응답

## 브라우저

- `GET /login`으로 로그인 폼과 CSRF 토큰을 받고 `POST /login`으로 제출한다. 인증 이후에는 서명된 세션 쿠키와 PostgreSQL에 저장된 세션을 확인한다. 쿠키는 HTTPS에서만 전송되며 `SameSite=Strict`, 세션 기한은 8시간이다. [인증](../src/callops/auth/routes.py) · [앱 미들웨어](../src/callops/web.py)
- 브라우저의 변경 요청은 폼 필드 `csrf`를 제출한다. `/api/tasks`와 `/api/schedules` 아래의 브라우저 API도 변경 요청을 폼으로 받는다. 응답은 JSON이며, 할 일과 직접 입력 일정을 삭제하면 본문 없이 204를 반환한다. 공통 요청 본문 한도는 16 KiB다. [인증](../src/callops/auth/routes.py) · [할 일 라우트](../src/callops/tasks.py) · [일정 라우트](../src/callops/schedule/routes.py)
- 공통 처리에서 인증 실패는 401, CSRF 실패는 403이다. 라우트가 직접 처리하지 않은 `Conflict`는 409 JSON으로, DB·파일 접근 실패는 503 `STORAGE_UNAVAILABLE`로 반환한다. 콘텐츠를 담은 응답에는 공통 `Cache-Control: no-store` 헤더를 적용한다. [공통 오류와 헤더](../src/callops/web.py)

| 경로 | 사용처 |
|---|---|
| `/`, `/recordings/{recording_id}` | 통화 목록과 상세. 녹음 하위 경로에서 분류, 메타데이터, 전사·원음, 일정·할 일 후보를 처리한다. [통화 라우트](../src/callops/calls/routes.py) · [일정 라우트](../src/callops/schedule/routes.py) |
| `POST /recordings/{recording_id}/retry/{job_id}` | 통화 상세에서 현재 최종 실패 작업의 단계만 다시 등록한다. CSRF 폼을 받고 성공 시 상세로 303을 반환한다. [재시도 계약](../docs/p2-p3-server.md#통화-상세의-처리-상태와-다시-시도) |
| `/search`, `/questions` | 전사 검색과 질문. RAG를 켜면 질문 상태 페이지가 추가된다. [검색 라우트](../src/callops/search/routes.py) |
| `/tasks`, `/api/tasks` | 할 일 화면과 목록·생성·변경 API. [할 일 라우트](../src/callops/tasks.py) |
| `/schedules`, `/api/schedules` | 캘린더 화면과 목록, 직접 입력 및 연결 일정 관리 API. [일정 라우트](../src/callops/schedule/routes.py) |

## 워커

- `/worker/` 요청은 `Authorization: Bearer …`로 워커를 식별한다. `GET /worker/readiness`는 실제 결과를 받는 워커인지 표시하고, 조건이 맞으면 RAG 계약 버전을 반환한다. `POST /worker/claim`은 이 버전을 받아 RAG 작업 임대 가능 여부를 판단한다. [인증](../src/callops/auth/routes.py) · [워커 라우트](../src/callops/processing/routes.py)
- `GET /worker/jobs/{job_id}/input`은 `X-Lease-Token`을 받고 입력 바이트와 입력 ID·버전 헤더를 돌려준다. `POST /worker/jobs/{job_id}/{action}`은 단계 보고를 JSON 객체로 받고, `result`는 원시 바이트와 `X-Result-Request-ID`를 받는다. `POST /worker/cleanup`은 워커 사본 정리를 조회하거나 보고한다. [워커 라우트](../src/callops/processing/routes.py)
- 워커 HTTP 본문 한도는 8 MiB다. RAG 결과에는 1 MiB 한도를 별도로 적용한다. 서버는 워커·임대·입력 버전과 단계별 기한을 검증한다. [앱 미들웨어](../src/callops/web.py) · [큐 검증](../src/callops/processing/queue.py) · [RAG 연동 계약](../docs/rag-worker-contract.md)
