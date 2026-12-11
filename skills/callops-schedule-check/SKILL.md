---
name: callops-schedule-check
description: Verify CallOps schedule candidate approval, manual calendar writes, mock Calendar delivery recovery, and linked schedule conflict handling.
---

# CallOps 일정 점검

1. [일정 흐름](../../context/schedule.md)에서 문제가 있는 객체를 확인한다. 통화 후보면 후보 revision·합의 여부·약속 시각·전사 근거를, 직접 입력이면 등록 요청 ID와 현재 일정 revision을 본다. 입력 약속 시각과 월간 표시 날짜는 한국 시간 기준으로 비교한다.
2. 전송 상태가 `UNKNOWN`이면 같은 일정 ID의 모의 이벤트와 해시의 대조 결과부터 확인한다. 이벤트가 없을 때는 현재 승인, 유효한 전사, 시작 시각이 신규 등록을 허용하는지 확인한다. 별도 이벤트를 만들어 재시도를 대체하면 응답 유실 복구를 검증할 수 없다.
3. 연결 일정이 충돌하면 마지막 동기화 버전, 현재 로컬 revision, 원격 버전을 대조한다. 양쪽 최신 내용을 보고 선택한 경우와 선택 후 한쪽이 다시 변경된 경우를 구분해 확인한다. 현재 값과 연결 당시 합의 스냅샷이 각각 올바른지 확인한다.
4. [하네스](../../docs/harness.md#실행)의 임시 PostgreSQL에서 P3를 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   ```

   - **후보·직접 입력** · 근거 검증, 시각 보정과 과거 약속 확인, 오래된 편집 거부, 중복 등록, 삭제 후 늦은 재전송, 근거 만료 후 현재 일정 보존을 확인한다. [일정 후보와 직접 입력 검사](../../tests/p3/test_schedule_candidates.py)
   - **전송·동기화** · 이벤트 생성 전후 응답 유실, 같은 이벤트 ID로 복구, 양쪽 동시 변경, 최신 버전 없는 충돌 해결 거부, 삭제 후 재생성 차단과 DB 실패 시 롤백을 확인한다. [전송 검사](../../tests/p3/test_schedule_candidates.py) · [동기화 검사](../../tests/p3/test_calendar_sync.py)
5. 결과에는 모의 Calendar로 확인한 범위를 적는다. 연결 일정의 웹 동작을 별도로 검사했다면 API 통합 결과와 브라우저 확인 결과를 구분한다.
