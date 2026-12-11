---
name: callops-notifications-check
description: Verify CallOps classification and review notification claims, delivery reports, authenticated review links, and isolated n8n and ntfy publishing.
---

# CallOps 알림 점검

1. [알림 흐름](../../context/notifications.md)에서 통화가 발행 조건을 만족하는지 확인한다. 분류 알림은 미분류 상태와 만료, 검토 알림은 업무 승인과 성공 분석의 입력·결과 산출물 가용성을 본다.
2. [하네스](../../docs/harness.md#실행)의 임시 PostgreSQL에서 P3를 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   ```

   [알림 테스트](../../tests/p3/test_notifications.py)에서 동시 claim, 동일 결과 재보고, 이전 시도 결과 거부, 결과 미보고, 확정 실패 재시도, 24시간 재알림과 만료를 확인한다. 링크 GET·HEAD는 로그인 후 통화 상태를 표시하며 분류와 AI 대기열이 그대로인지 확인한다.
3. 격리 전송을 시험할 때는 [C4 연동 계약](../../docs/01-project.md#c4--공용-n8n에-callops-알림-연결)을 참고한다. 비활성 export를 사용하고 API 주소, 검토 주소, 발행 주소의 역할을 대조한다. 시험 토픽과 분리된 API·발행·구독 자격으로 합성 분류·검토 알림을 수동 발행하고, 사용자 수신과 서버 결과 보고를 각각 확인한다.
4. 누락이 있으면 n8n의 claim 응답, ntfy 발행 응답, CallOps 결과 보고를 순서대로 본다. `FAILED`는 재시도 시각과 시도 횟수, `UNKNOWN`은 수신 기록과 일치하는지 확인한다. 발행 여부가 불명확한 건은 새 발행보다 결과 대조가 먼저다. 로그나 실행 데이터에 원문·연락처·토큰을 남기지 않는다.
5. 완료 보고에서 CallOps API 통합 검사와 n8n·ntfy 실제 발행 검사를 구분한다. [운영 푸시 보관 상태](../../docs/home-server-deployment.md#푸시-보관-상태)를 확인하고 활성화나 실기기 점검은 해당 변경이 요청된 경우에 수행한다.
