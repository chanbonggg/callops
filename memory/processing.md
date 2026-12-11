# 처리 큐와 워커 결정

- **서버가 작업과 시도의 유효성을 결정한다.** PostgreSQL의 작업·시도·입출력 소속 제약과 서버의 활성 임대 검사는 함께 적용된다. heartbeat로 임대를 연장해도 준비·실행·업로드 기한을 늘릴 수 없다. 승인 철회나 입력 만료로 취소된 시도는 뒤늦은 새 결과를 반영할 수 없다. [무결성 제약](../migrations/008_processing_integrity.sql) · [큐 상태 전이](../src/callops/processing/queue.py)
- **업로드 재요청은 최초 결과를 재확인한다.** 워커는 재시작 후 기존 요청 ID와 바이트를 그대로 사용한다. 서버가 이미 수락했다면 기존 ACK를 돌려주며, 산출물이 만료됐어도 파일을 다시 쓰지 않는다. 결과 구조를 바꾸면 spool 재전송, ACK 유실, 결과 파일과 DB 기록 사이의 실패를 함께 검증한다. [워커 재시작 처리](../ai-worker/app/worker.py) · [큐 테스트](../tests/p3/test_queue.py) · [만료 테스트](../tests/p3/test_retention.py)
- **임대 회수와 사본 삭제 확인은 별개다.** 정리 요청이 남으면 같은 워커의 새 claim을 차단한다. 워커가 엔진 그룹의 종료를 확인할 수 없으면 종료 표식과 파일을 보존한다. 새 작업을 재개하려면 실행 종료와 관리 사본 정리를 확인할 수 있어야 한다. [큐의 정리 처리](../src/callops/processing/queue.py) · [워커 프로세스 관리](../ai-worker/app/worker_engine.py)
- **실제 모델 결과는 지정한 워커에만 허용한다.** 가짜 워커도 같은 API에 합성 결과를 보낸다. 실제 결과 허용 범위나 RAG 계약을 변경할 때는 워커 지정, 버전 협상, 입력 검증과 단계별 ACK를 함께 확인한다. [실제 결과 통합 검사](../tests/p3/test_real_worker.py) · [RAG 연동 계약](../docs/rag-worker-contract.md)
