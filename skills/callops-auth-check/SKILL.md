---
name: callops-auth-check
description: Verify CallOps login, session expiry or revocation, browser CSRF, and worker or notification authentication after changing authentication code, settings, or proxy routing.
---

# CallOps 인증 회귀 검증

1. [인증 흐름](../../context/auth.md)에서 변경이 걸린 경로와 자격 증명을 찾는다. 쿠키·허용 호스트·본문 제한이면 `web.py`, 로그인·세션·CSRF·Bearer 분기면 `auth/routes.py`부터 확인한다.
2. 로컬에서는 [설정 예시](../../.env.example)를 이름 목록으로 참고하고, 별도 시험 환경에 소유자 ID·scrypt 해시·세션 서명 키·워커 토큰을 설정한다. 알림 인증도 확인할 때는 별도의 알림 토큰을 사용한다. 브라우저 확인은 신뢰할 수 있는 시험용 HTTPS 주소에서 수행한다.
3. [임시 PostgreSQL 검사](../../docs/harness.md#실행)를 실행한다. 브라우저 인증 변경은 P2로 확인하고, 워커·알림 Bearer나 공통 미들웨어 변경이 포함되면 P3까지 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P2
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   ```

4. 변경 범위에 맞는 결과를 확인한다.
   - **P2 브라우저** · 로그인 폼과 허용된 정적 리소스, 쿠키 플래그, 잘못된 호스트 및 과대 본문 거부, CSRF 403, 로그인 실패 401과 제한 429, 로그아웃한 쿠키의 재사용 차단, DB 세션 만료. [인증 테스트](../../tests/p2/test_ingestion.py)
   - **P3 서비스** · 워커 토큰 없이 작업을 가져올 수 없는지, 올바른 토큰을 넣어도 작업별 임대 조건이 적용되는지, 알림 API가 전용 토큰을 요구하는지, 알림 검토 링크가 로그인 후 목적지로 돌아오는지 확인한다. [큐 테스트](../../tests/p3/test_queue.py) · [알림 테스트](../../tests/p3/test_notifications.py)
   - **프록시와 공개 주소 변경** · 허용된 운영 점검 범위에서 공개 첫 주소의 로그인 이동, 미인증 녹음 차단, 공개 워커 경로 차단을 확인한다. P2/P3 결과와 공개 라우팅 점검 결과를 구분한다. [홈서버 웹 접속 계약](../../docs/01-project.md#홈서버-웹-접속)
5. 실패하면 400은 허용 호스트, 401은 경로별 자격 증명이나 DB 세션, 403은 CSRF, 413은 본문 크기·multipart 필드 수, 429는 로그인 제한 상태부터 확인한다. 서비스 자격 증명과 요청 폼 원문을 기록하지 않는다.
