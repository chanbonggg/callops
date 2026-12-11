---
name: callops-tasks-check
description: Verify CallOps task deadlines and lifecycle transitions, manual task replay, and call proposal approval or linking after reanalysis.
---

# CallOps 할 일 점검

1. [할 일 흐름](../../context/tasks.md)에서 현재 할 일과 검토 중인 후보를 구분한다. 중복 등록은 등록 요청 ID와 입력값, 수정 경합은 현재 revision, 후보 승인·연결 경합은 후보 revision과 통화의 결과 결정 버전을 확인한다.
2. 기한 문제가 있으면 날짜만 지정, 날짜와 시각 지정, 기한 미정을 각각 비교한다. 주입한 시계로 날짜 마감 당일 마지막 순간과 다음 날 한국 자정을 확인한다. 상태를 완료·취소한 항목과 미완료 항목의 기한 초과 필터도 비교한다.
3. 후속 분석 후보는 전사 버전과 후보 근거를 먼저 확인한다. 기존 항목에 연결할 때 제목·기한·완료 상태가 유지되는지, 별도 승인일 때만 새 할 일이 생기는지 본다. 후보 만료 후에는 현재 할 일과 근거 링크를 각각 확인한다.
4. [하네스](../../docs/harness.md#실행)의 임시 PostgreSQL로 P3를 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   ```

   - **직접 입력·현재 할 일** · 세션과 CSRF, 등록 응답 유실 후 동일 요청, 변경된 본문의 충돌, 오래된 revision, 완료·취소·재열기 및 삭제 후 지연 재요청을 확인한다. [할 일 통합 검사](../../tests/p3/test_tasks.py)
   - **통화 후보** · 잘못된 근거 거부, 동시 승인에서 한 건만 생성, 후보 만료 뒤 할 일 보존, 이미 완료한 할 일에 재분석 후보 연결, 통화 전체 삭제에 따른 내용 정리를 확인한다. [후보 통합 검사](../../tests/p3/test_task_candidates.py)
