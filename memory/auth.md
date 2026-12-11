# 인증 결정과 구현 제약

- **개인용 단일 소유자.** 로그인은 설정으로 지정한 소유자 한 명을 대상으로 한다. 로그인 검증을 여러 계정으로 넓히는 작업에는 서비스와 DB의 데이터 소유 범위 설계도 포함된다. [앱 설정](../src/callops/web.py) · [인증 스키마](../migrations/002_ingestion_queue.sql)
- **세션 유효성은 PostgreSQL에서 확인한다.** 브라우저의 서명된 쿠키는 토큰을 전달하고, DB 행은 세션을 즉시 폐기하고 발급 시각 기준 만료를 적용할 수 있게 한다. 쿠키나 세션 저장 방식을 바꿀 때는 로그아웃 이전 쿠키의 재사용과 발급 8시간 뒤 접근을 확인한다. [세션 검증·폐기](../src/callops/auth/routes.py) · [세션 테스트](../tests/p2/test_ingestion.py)
- **서비스별 인증과 기능별 권한 검사를 유지한다.** 워커 Bearer는 워커 ID를 식별하고, 작업 임대는 처리 큐가 확인한다. 알림 Bearer는 별도 설정이고, 알림 검토 링크를 여는 브라우저에는 소유자 세션이 필요하다. 토큰이나 프록시 경로를 변경하면 웹·워커·알림 경계를 함께 확인한다. [공통 인증](../src/callops/auth/routes.py) · [큐 구현](../src/callops/processing/queue.py) · [알림 라우트](../src/callops/notifications.py)
