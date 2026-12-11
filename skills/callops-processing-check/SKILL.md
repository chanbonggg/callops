---
name: callops-processing-check
description: Verify CallOps queue and desktop worker changes, including lease deadlines, result replay after lost acknowledgements, stage retries, and worker copy cleanup.
---

# CallOps 처리·워커 점검

1. [서버 큐와 AI 워커](../../context/processing.md)에서 마지막으로 확인된 단계를 찾는다. 통화 상세의 처리 상태와 작업 단계, 오류 코드, 기한을 본다. 결과나 입력 원문, 토큰은 진단 자료에 넣지 않는다.
2. `WAITING_FOR_FILE`이나 입력 오류는 원음 또는 고정 전사의 가용성과 만료를 먼저 확인한다. `WORKER_NOT_CLEAN`은 이전 시도의 종료·사본 확인이 남았는지 본다. `ENGINE_STOP_UNCONFIRMED`는 모델 프로세스 종료를 확인해야 하는 상태다. [서버 상태 전이](../../src/callops/processing/queue.py) · [워커 실행기](../../ai-worker/app/worker_engine.py)
3. ACK가 끊긴 경우에는 작업을 새로 만드는 경로보다 기존 시도의 `status`와 spool 재전송 흐름을 확인한다. 기존 ACK 또는 같은 요청 ID·결과 바이트로 재시도하는 로그를 확인하고, 정리 보고 후 새 claim이 가능한지 확인한다. [워커 재개 흐름](../../ai-worker/app/worker.py)
4. 저장소 루트에서 변경 경로에 맞춰 합성 데이터 검사를 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   python -m unittest discover -s ai-worker/tests -v
   ```

   - **서버 P3** · 동시 claim, 이전 임대 거부, heartbeat와 단계 기한 분리, ACK 유실, 취소 뒤 업로드 거부, 파일·DB 경계 복구를 확인한다. 통화 상세가 바뀌면 전사·분석 단계별 재시도와 기존 승인 보존을 함께 확인한다. [큐 테스트](../../tests/p3/test_queue.py) · [재시도 테스트](../../tests/p3/test_processing_retry.py)
   - **워커 모의 검사** · [D1 Python 환경](../../ai-worker/README.md#gpu-없이-코드-검사)에서 입력 바인딩, 동일 바이트 재전송, 가짜 모델 기한 초과와 프로세스 종료 확인을 검사한다. RAG 변경은 계약 버전, 스냅샷, `result_id`, 컨텍스트 초과 보고도 검사한다. [워커 테스트](../../ai-worker/tests/test_worker.py) · [RAG 통합 검사](../../tests/p3/test_rag.py)
5. GPU와 실제 모델 실행이 변경에 포함된 경우 [D5 합성 실행](../../ai-worker/README.md#d5-워커-실행--wsl-데스크톱)을 참고한다. 실행 결과를 보고할 때 기본 하네스, PostgreSQL 통합, POSIX 워커 왕복, 실제 GPU 검증의 실행 범위를 각각 적는다.
