# 분류·검토 알림

CallOps가 알림 자격 조건과 결과를 PostgreSQL에 저장한다. 공용 n8n은 알림을 한 건 가져와 ntfy에 발행하고 결과를 보고한다. 저장소의 운영 기록에는 합성 푸시를 검증한 뒤 웹 직접 확인으로 전환하고 전용 푸시 경로를 중지했다고 명시돼 있다. [운영 기록](../docs/home-server-deployment.md#푸시-보관-상태) · [검증 이력](../docs/progress-checklist.md#공용-n8n과-callops-알림-완료-체크리스트)

## 알림 대상과 전송 상태

| 대상 | 발행 조건과 반복 |
|---|---|
| `CLASSIFICATION_PENDING` | 유효한 미분류 또는 보류 통화. 성공한 발행 기준 24시간 간격으로 최대 두 번 재알림한다. 통화의 최초 만료 시각은 그대로다. |
| `REVIEW_READY` | 승인된 업무 통화에 성공한 분석과 가용한 입력·결과 산출물이 있다. 성공한 발행 이후 재알림 대상으로 선정하지 않는다. |

1. 전용 Bearer로 `POST /notification-api/claim`을 호출한다. 서버는 통화·종류별 전송 행을 관리하면서 알림 ID, 시도 ID, 종류, 검토 상대 경로를 반환한다. 대상이 비었으면 `notification: null`이다.
2. [n8n export](../deploy/n8n/callops-notifications.json)의 발행 단계는 고정 문구, 시험 토픽, 검토 URL을 조합해 ntfy에 보낸다. 수신기 설정은 [ntfy Compose](../deploy/ntfy/compose.yaml)에 있으며 발행과 구독 권한을 나눈다.
3. n8n은 같은 전용 Bearer로 `POST /notification-api/{id}/result`에 시도 ID와 결과를 보고한다. 현재 시도에 같은 결과를 다시 보고할 수 있다. 확정 실패는 첫 시도를 포함해 최대 세 번이고 재시도 간격은 5분이다. 시간 초과 등 전송 여부를 판단하기 어려운 경우는 `UNKNOWN`으로 남기며 자동 재발송 대상에서 제외한다. 다음 claim에서 2분 기한이 지난 미보고 시도도 `UNKNOWN`으로 바꾼다.

[알림 API 구현](../src/callops/notifications.py) · [알림 스키마](../migrations/014_notifications.sql) · [연동 계약](../docs/01-project.md#callops-알림-api와-비활성-워크플로우)

## 검토 링크

검토 링크의 UUID는 알림 행을 가리킨다. 브라우저에서 인증이 필요하면 로그인으로 이동한 뒤 검토 링크로 돌아온다. 받은 링크를 GET·HEAD로 열면 통화의 현재 상태를 기준으로 상세 또는 만료·삭제 안내를 표시한다. 통화 분류와 업무 승인은 기존 웹의 POST에서 처리한다. [인증 경계](auth.md) · [알림 링크 통합 검사](../tests/p3/test_notifications.py) · [알림 점검 절차](../skills/callops-notifications-check/SKILL.md)
