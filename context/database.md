# PostgreSQL과 저장 상태

## 역할과 마이그레이션

- [부트스트랩 SQL](../deploy/server/bootstrap.sql)은 전용 DB에 `callops` 스키마와 `vector` 확장을 준비한다. 스키마 소유자는 `callops_migrator`다. `callops_app`은 스키마 사용 권한과 일반 테이블의 읽기·쓰기 권한을 받는다.
- [마이그레이션 러너](../src/callops/db.py)는 번호가 붙은 SQL을 정렬해 트랜잭션에서 적용한다. advisory lock으로 실행을 직렬화하고 `schema_migrations`에 파일명과 SHA-256을 기록한다. 적용된 SQL은 보존하고 스키마 변경은 새 번호의 파일로 추가한다.
- 앱 시작 검사는 역할과 권한, 전체 마이그레이션 이름·해시 일치 여부를 검증한다. 마이그레이션은 별도 설정으로 `manage.py migrate`를 호출해 적용한다. [설정 검증](../src/callops/config.py) · [관리 명령](../scripts/manage.py)

## 주요 스키마

| 영역 | 테이블과 제약 |
|---|---|
| 수신·인증 | `recordings`의 SHA-256이 중복 녹음을 식별한다. `receipts`, `rejected_receipts`, `classification_events`가 수신·분류를 기록한다. `sessions`, `login_limits`는 브라우저 인증에 사용한다. [001](../migrations/001_initial.sql) · [002](../migrations/002_ingestion_queue.sql) |
| 처리 큐 | `jobs`, `attempts`, `artifacts`를 연결한다. 복합 외래 키로 활성 시도의 작업 소속과 입출력 산출물의 녹음 소속을 검증한다. claim은 `FOR UPDATE OF j SKIP LOCKED`를 사용한다. [008](../migrations/008_processing_integrity.sql) · [큐 구현](../src/callops/processing/queue.py) |
| 일정 | `schedules`의 `start_at`은 약속 시각이다. `schedule_candidates`, `schedule_approvals`가 후보와 승인 버전을 연결한다. `calendar_deliveries`, `mock_calendar_events`는 모의 전송 및 동기화 상태를 저장한다. 기존 종료 값과 승인 스냅샷은 읽을 수 있다. [007](../migrations/007_schedule_model.sql) · [012](../migrations/012_mock_calendar_sync.sql) · [015](../migrations/015_single_schedule_time_and_task_due_date.sql) |
| 할 일 | `tasks`와 `task_candidates`는 날짜 마감 `due_date` 또는 시각 마감 `due_at` 중 하나를 저장한다. 두 값이 비어 있으면 기한 미정이다. `task_candidates`는 녹음과 전사 근거 및 연결된 할 일을 추적한다. [010](../migrations/010_call_task_candidates.sql) · [015](../migrations/015_single_schedule_time_and_task_due_date.sql) |
| RAG | `rag_chunks`는 산출물·위치별 발췌와 1024차원 벡터를 저장한다. `rag_questions`는 질문과 근거·결과 기한을, `rag_schedule`은 워커별 질문 처리 순서를 위한 상태를 저장한다. 부분 고유 인덱스가 녹음 처리, 임베딩 배치, 질문 단계의 중복을 제어한다. [013](../migrations/013_call_rag.sql) |
| 분류·검토 알림 | `notification_deliveries`는 통화와 알림 종류마다 전송 상태·시도 ID·재시도 기한을 하나씩 기록한다. [014](../migrations/014_notifications.sql) |

## 파일과 보관 상태

원음과 전사·분석 파일은 데이터 디렉터리에 있다. 업무 통화의 원음 기한은 수신 시각부터 30일이며, 전사·분석 산출물의 기한은 수락 시점부터 90일이다. 원음 만료와 산출물 만료는 따로 처리한다. DB 상태 변경과 파일 정리는 복구 루프에서 조정하며, 파일 삭제 실패나 워커의 미확인 정리는 다음 처리 대상으로 남는다. [보관 필드](../migrations/011_retention_cleanup.sql) · [파일 복구](../src/callops/calls/service.py) · [결과 저장과 청소](../src/callops/processing/queue.py)
