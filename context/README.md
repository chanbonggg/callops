# CallOps 작업별 문서 목차

[공통 시작점](../AGENTS.md#공통-시작점)을 확인한 뒤 요청과 가장 가까운 행의 첫 참조를 연다. 확인할 사항이 생기면 추가 참조의 해당 절을 읽는다.

| 작업 | 첫 참조 | 확인이 필요할 때 |
|---|---|---|
| 프로젝트 온보딩, 기능 위치 찾기 | [모듈 구성](architecture.md#디렉터리와-책임) | [서비스 개요](../README.md) · [처리 흐름](architecture.md#처리-흐름) |
| 로그인, 세션, CSRF | [인증 모듈](../src/callops/auth/AGENTS.md) | [브라우저 HTTP 계약](api-rules.md#브라우저) · [앱 조립](../src/callops/web.py) |
| 녹음 수집·분류, 전사·원음 조회 | [통화 모듈](../src/callops/calls/AGENTS.md) | [수집·분류 실행](../docs/p2-p3-server.md#수집분류) · [파일과 보관 상태](database.md#파일과-보관-상태) · [갤럭시 SFTP 연결](../docs/home-server-deployment.md#갤럭시에서-홈서버로-직접-받기) |
| 분류·검토 알림, 공용 n8n | [알림 API](../src/callops/notifications.py) · [C4 연동 계약](../docs/01-project.md#c4--공용-n8n에-callops-알림-연결) | [공용 n8n 운영](../docs/03-server.md) |
| 전사 검색, 통화 질문 | [검색 모듈](../src/callops/search/AGENTS.md) | [pgvector와 질문 워커](../docs/p2-p3-server.md#pgvector와-질문-워커) |
| 일정 후보, 직접 입력 일정, Calendar 동기화 | [일정 모듈](../src/callops/schedule/AGENTS.md) | [연결 일정 동기화 API](../docs/p2-p3-server.md#연결-일정-양방향-동기화-api) · [Google Calendar 연동 계획](../docs/google-calendar-plan.md) |
| 할 일 목록·편집, 통화에서 나온 할 일 후보 | [할 일 화면·API](../src/callops/tasks.py) · [후보 구현](../src/callops/task_candidates.py) | [후보 검토 계약](../docs/p2-p3-server.md#통화에서-나온-할-일-후보-검토) |
| 작업 큐, 임대, 결과 재시도 | [처리 모듈](../src/callops/processing/AGENTS.md) | [워커 HTTP 계약](api-rules.md#워커) · [RAG 서버·워커 연동 계약](../docs/rag-worker-contract.md) |
| 데스크톱 워커, GPU, 모델 | [AI 워커 지침](../ai-worker/AGENTS.md) | [워커 실행](../ai-worker/README.md) · [데스크톱 계획](../docs/02-desktop.md) |
| PostgreSQL 역할·스키마·마이그레이션 | [역할과 마이그레이션](database.md#역할과-마이그레이션) | [주요 스키마](database.md#주요-스키마) · [DB 시작 검사](../src/callops/db.py) |
| 로컬 실행, 홈서버 배포, 공용 n8n | [실행과 배포 구성](deployment.md) | [홈서버 운영](../docs/home-server-deployment.md) · [공용 n8n 계획](../docs/03-server.md) |
| 회귀 테스트, 완료 기준, 반복 절차 | [하네스 실행](../docs/harness.md#실행) | [단계별 완료 증거](../docs/harness.md#p1p3-완료-증거) · [반복 작업 지침](../skills/README.md) |
| 요구사항, 진행 범위, 장기 기술 제약 | [프로젝트 계약](../docs/01-project.md) · [진행 체크리스트](../docs/progress-checklist.md) | [기술 결정과 구현 제약](../memory/engineering-notes.md) |
