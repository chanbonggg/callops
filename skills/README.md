# CallOps 반복 작업 지침

구현 위치는 [프로젝트 지도](../context/README.md), 변경 시 지켜야 할 결정은 [기술 결정 목차](../memory/README.md)를 참고한다.

| 작업 | 참조 |
|---|---|
| 새 CallOps 채팅에서 요청에 맞는 문서·코드 찾기 | [CallOps 작업 맥락 찾기](callops-context-router/SKILL.md) |
| 로그인·세션·CSRF 또는 워커·알림 인증 변경 검증 | [CallOps 인증 회귀 검증](callops-auth-check/SKILL.md) |
| 로컬 환경 준비와 단계별 회귀 검사 | [루트 작업 지침](../AGENTS.md) · [하네스](../docs/harness.md) |
| DB 역할 준비와 마이그레이션 | [P1 실행 절차](../docs/p1-foundation.md) · [스키마와 제약](../context/database.md) |
| 녹음 수신 누락·중복, 분류·재생·삭제 변경 검증 | [CallOps 통화 점검](callops-calls-check/SKILL.md) |
| 큐·AI 워커 변경 검증, ACK 유실과 사본 정리 점검 | [CallOps 처리·워커 점검](callops-processing-check/SKILL.md) |
| 전사 검색 누락, 질문 대기·인용 문제 점검 | [CallOps 검색·질문 점검](callops-search-check/SKILL.md) |
| 일정 후보 승인, 직접 입력, 모의 Calendar 전송·충돌 점검 | [CallOps 일정 점검](callops-schedule-check/SKILL.md) |
| 할 일 마감·상태 전이, 통화 후보 승인·연결 점검 | [CallOps 할 일 점검](callops-tasks-check/SKILL.md) |
| 분류·검토 알림 누락, 결과 재보고, n8n·ntfy 격리 시험 | [CallOps 알림 점검](callops-notifications-check/SKILL.md) |
| 서버 배포 전후 점검, 마이그레이션·상태 확인 | [CallOps 배포 점검](callops-deployment-check/SKILL.md) |
