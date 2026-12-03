# CallOps 아키텍처

CallOps 서버는 Python·Starlette 앱 한 개로 구성된다. [앱 팩토리](../src/callops/web.py)는 DB 준비 상태를 검사하고 파일 복구를 실행한 뒤 기능별 라우트와 미들웨어를 조립한다. 데스크톱 AI는 [별도 워커](../ai-worker/app/worker.py)로 실행되며 서버의 HTTPS API를 통해 한 번에 하나의 단계를 처리한다.

## 디렉터리와 책임

| 경로 | 구현 책임 |
|---|---|
| [src/callops/auth](../src/callops/auth/AGENTS.md) | 소유자 로그인, DB 세션, CSRF, 워커 Bearer 인증 |
| [src/callops/calls](../src/callops/calls/AGENTS.md) | 녹음 수집·형식 검사·분류, 전사 및 원음 조회, 보관과 복구 |
| [src/callops/processing](../src/callops/processing/AGENTS.md) | 작업 임대, 단계·결과 검증, 재시도·사본 정리, RAG 작업 |
| [src/callops/search](../src/callops/search/AGENTS.md) | 키워드 검색, 통화 질문 및 전사 근거 표시 |
| [src/callops/schedule](../src/callops/schedule/AGENTS.md) | 일정 후보 검토, 직접 입력 일정, 모의 Calendar 동기화 |
| [tasks.py](../src/callops/tasks.py), [task_candidates.py](../src/callops/task_candidates.py) | 할 일 화면과 API, 통화에서 추출한 할 일 후보 검토 |
| [ai-worker](../ai-worker/AGENTS.md) | 전사·분석·임베딩·답변 실행, 워커 로컬 사본·프로세스 관리 |
| `scripts/`, `tests/` | 운영 명령, 개발 하네스, 단계별 테스트와 합성 fixture. [관리 명령](../scripts/manage.py) · [하네스](../docs/harness.md) |
| `migrations/`, `deploy/server/` | 스키마 변경 이력, PostgreSQL 초기화와 앱 컨테이너 구성. [마이그레이션 러너](../src/callops/db.py) · [Compose](../deploy/server/compose.yaml) |

## 처리 흐름

1. Tailscale SFTP에서 완료된 파일은 `manage.py receive`가 내부 수신함으로 옮겨 검사한다. 완료 파일을 수동으로 등록할 때는 파일명과 SHA-256으로 `manage.py ingest`를 호출한다. 두 경로는 동일한 수집 서비스로 PostgreSQL에 미분류 상태를 기록한다. [자동 수신기](../src/callops/calls/receive.py) · [관리 명령](../scripts/manage.py)
2. 사용자가 업무 통화로 분류하면 서버가 STT 작업을 등록한다. 워커가 작업을 임대해 가져가고, 결과를 서버에 제출한다. 분석 작업은 저장한 전사 산출물을 입력으로 사용한다. [분류](../src/callops/calls/service.py) · [큐](../src/callops/processing/queue.py)
3. 원음과 전사·분석 산출물의 바이트는 서버 데이터 디렉터리에 저장한다. DB는 녹음·산출물 식별자, 작업 상태, 파일 가용성과 삭제 상태를 관리한다. 정리 시 서버와 워커 사본 상태를 추적한다. [DB와 파일 경계](database.md)
4. 브라우저에서 전사 버전과 구간에 고정된 근거를 열고, 일정·할 일 후보를 별도로 검토한다. 질문은 기본 어휘 기반 경로 또는 설정으로 활성화한 pgvector·데스크톱 워커 경로를 사용한다. [전사 조회](../src/callops/calls/routes.py) · [질문 라우트](../src/callops/search/routes.py)
