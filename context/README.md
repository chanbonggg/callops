# CallOps 작업별 문서 목차

[공통 시작점](../AGENTS.md#공통-시작점)을 확인한 뒤 요청과 가장 가까운 행의 첫 참조를 연다. 확인할 사항이 생기면 추가 참조의 해당 절을 읽는다.

반복 절차는 [작업 스킬 목차](../skills/README.md), 변경 전에 확인할 기술 결정은 [기술 결정 목차](../memory/README.md)에서 찾는다.

| 작업 | 첫 참조 | 확인이 필요할 때 |
|---|---|---|
| 프로젝트 온보딩, 기능 위치 찾기 | [모듈 구성](architecture.md#디렉터리와-책임) | [서비스 개요](../README.md) · [처리 흐름](architecture.md#처리-흐름) |
| 로그인, 세션, CSRF, 서비스 자격 증명 | [인증 흐름과 경계](auth.md) | [인증 모듈](../src/callops/auth/AGENTS.md) · [브라우저 HTTP 계약](api-rules.md#브라우저) |
| 녹음 수집·분류, 전사·원음 조회, 만료·삭제 | [통화 수명주기](calls.md) | [통화 모듈](../src/callops/calls/AGENTS.md) · [파일과 보관 상태](database.md#파일과-보관-상태) · [갤럭시 SFTP 연결](../docs/home-server-deployment.md#갤럭시에서-홈서버로-직접-받기) |
| 분류·검토 알림, 공용 n8n과 ntfy | [분류·검토 알림](notifications.md) | [C4 연동 계약](../docs/01-project.md#c4--공용-n8n에-callops-알림-연결) · [공용 n8n 운영](../docs/03-server.md) |
| 전사 검색, 통화 질문 | [전사 검색과 통화 질문](search.md) | [검색 모듈](../src/callops/search/AGENTS.md) · [RAG 계약](../docs/rag-worker-contract.md) |
| 일정 후보, 직접 입력 일정, Calendar 동기화 | [일정 검토와 Calendar 동기화](schedule.md) | [일정 모듈](../src/callops/schedule/AGENTS.md) · [연결 일정 동기화 API](../docs/p2-p3-server.md#연결-일정-양방향-동기화-api) |
| 할 일 목록·편집, 통화에서 나온 할 일 후보 | [할 일과 통화 후보](tasks.md) | [직접 입력 API](../docs/p2-p3-server.md#직접-입력-할-일-api) · [후보 검토 계약](../docs/p2-p3-server.md#통화에서-나온-할-일-후보-검토) |
| 작업 큐, 임대, 결과 재전송, 워커 사본 정리 | [서버 큐와 AI 워커](processing.md) | [처리 모듈](../src/callops/processing/AGENTS.md) · [워커 HTTP 계약](api-rules.md#워커) · [RAG 연동 계약](../docs/rag-worker-contract.md) |
| 데스크톱 워커, GPU, 모델 | [서버 큐와 AI 워커의 실행 경계](processing.md#워커와-모델) | [AI 워커 지침](../ai-worker/AGENTS.md) · [워커 실행](../ai-worker/README.md) |
| PostgreSQL 역할·스키마·마이그레이션 | [역할과 마이그레이션](database.md#역할과-마이그레이션) | [주요 스키마](database.md#주요-스키마) · [DB 시작 검사](../src/callops/db.py) |
| 로컬 실행, 홈서버 배포, 상태 확인과 복구 | [실행과 배포 구성](deployment.md) | [홈서버 운영](../docs/home-server-deployment.md) · [배포 점검 스킬](../skills/callops-deployment-check/SKILL.md) |
| 회귀 테스트, 완료 기준, 반복 절차 | [하네스 실행](../docs/harness.md#실행) | [단계별 완료 증거](../docs/harness.md#p1p3-완료-증거) · [반복 작업 지침](../skills/README.md) |
| 요구사항, 진행 범위, 장기 기술 제약 | [프로젝트 계약](../docs/01-project.md) · [진행 체크리스트](../docs/progress-checklist.md) | [기술 결정과 구현 제약](../memory/engineering-notes.md) |
