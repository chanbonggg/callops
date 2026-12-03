# 기술 결정과 구현 제약

## 변경 시 유지할 결정

- 큐 상태는 PostgreSQL에서 관리한다. 중복 실행과 지연 결과의 수락 여부는 작업·시도·입력 소속 제약과 서버의 활성 임대 확인에 의존한다. 결과 ACK 유실과 재전송을 바꾸면 동일 요청의 재수락 경로와 워커 사본 청소를 함께 확인한다. [큐 구현](../src/callops/processing/queue.py) · [워커 재시작 처리](../ai-worker/app/worker.py)
- 통화의 업무 승인, 전사·분석 작업, 일정·할 일 후보의 승인은 서로 다른 상태 전이다. 모델의 추출 결과는 근거가 연결된 후보로 저장하고 웹에서 별도로 결정한다. [업무 분류](../src/callops/calls/service.py) · [일정 후보](../src/callops/schedule/service.py) · [할 일 후보](../src/callops/task_candidates.py)
- 전사 근거는 전사 산출물과 구간 ID를 가리킨다. DB가 산출물을 사용할 수 없다고 판단하거나 보관 기한이 지났을 때 조회·정리 경로도 함께 확인한다. [전사·원음 라우트](../src/callops/calls/routes.py) · [보관 처리](../src/callops/calls/service.py)

## 현재 구현의 범위

- 브라우저 로그인은 설정으로 지정한 소유자 한 명을 대상으로 한다. 다른 사용자 계정을 추가하는 기능에는 로그인과 데이터 소유 범위를 함께 설계해야 한다. [로그인 구현](../src/callops/auth/routes.py) · [앱 설정](../src/callops/web.py)
- 일정 전송과 동기화는 DB에 저장하는 모의 Calendar 구현을 사용한다. 홈서버의 SFTP 자동 수신과 완료 체크섬을 받는 수동 수신은 같은 검증·중복 방지 경로를 공유한다. 분류와 검토는 웹에서 직접 한다. 실제 외부 연동과 환경별 검증 상태는 [진행 체크리스트](../docs/progress-checklist.md)에서 관리한다. [Calendar 구현](../src/callops/schedule/calendar.py) · [수집 명령](../scripts/manage.py)
- 벡터 검색은 전사 범위와 모델 해시로 청크를 필터링한 뒤 코사인 거리로 정렬한다. 현재 마이그레이션에는 벡터 검색용 ANN 인덱스가 없다. 임베딩을 교체할 때는 서버의 모델 해시·1024차원 계약, 워커 출력과 기존 청크를 함께 검토한다. [벡터 검색](../src/callops/processing/rag.py) · [RAG 스키마](../migrations/013_call_rag.sql) · [워커 임베딩](../ai-worker/app/rag.py)
- RAG 통합 테스트의 데스크톱 워커 프로세스 왕복은 POSIX에서 실행한다. Windows의 서버 테스트 결과를 그 경로의 실행 결과로 기록하지 않는다. [RAG 통합 테스트](../tests/p3/test_rag.py)
