# 인증 흐름과 경계

Starlette 앱의 공통 인증 미들웨어가 요청 경로에 따라 브라우저, 워커, 알림 서비스의 자격 증명을 확인한다. 기능별 라우트는 인증 결과를 사용해 해당 리소스와 상태를 검사한다. [앱 조립](../src/callops/web.py) · [인증 구현](../src/callops/auth/routes.py)

| 요청 | 공통 인증 | 이후 확인 |
|---|---|---|
| 브라우저 보호 경로 | 서명된 쿠키의 토큰을 해시해 PostgreSQL의 유효한 세션을 조회하고 `request.state.login`에 저장한다. 변경 요청은 폼의 CSRF를 검증한다. | 기능별 라우트와 서비스가 현재 상태와 요청 대상으로 해당 동작이 가능한지 확인한다. |
| `/worker/` | 등록된 Bearer 토큰으로 `request.state.worker`를 채운다. | 처리 큐에서 워커 ID, 작업 임대, 단계와 기한을 확인한다. |
| `/notification-api/` | 설정된 알림 전용 Bearer 토큰을 확인한다. 토큰이 미설정이면 401을 반환한다. | 알림 라우트에서 요청과 알림 상태를 확인한다. |

## 로그인과 세션

1. `GET /login`에서 로그인 폼과 로그인용 CSRF를 받는다. 로그인 화면의 CSS와 워드마크는 접속 전에도 GET·HEAD로 조회할 수 있다.
2. `POST /login`에서 로그인용 CSRF, 소유자 ID, scrypt 비밀번호 해시를 검사한다. PostgreSQL의 `login_limits` 단일 행을 잠가 실패를 집계한다. 다섯 번째 실패까지 401을 반환하고, 이후 5분간 로그인 시도에 429를 반환한다. 성공하면 실패 횟수를 초기화한다.
3. 로그인에 성공하면 쿠키에 세션 토큰을 넣는다. PostgreSQL의 `sessions`에는 토큰 해시·세션 CSRF·만료 시각을 저장한다. DB 세션은 발급 시점부터 8시간 유효하다. `POST /logout`은 해당 DB 행을 삭제하고 쿠키 세션을 비운다.
4. 인증이 필요한 일반 경로에 유효한 세션 없이 접근하면 앱은 401을 반환한다. 유효한 UUID가 담긴 알림 검토 링크의 GET·HEAD는 목적지를 쿠키 세션에 저장하고 로그인으로 303을 반환한다. 로그인에 성공하면 해당 경로로 돌아간다.

쿠키에는 `Secure`, `HttpOnly`, `SameSite=Strict`가 적용된다. 브라우저 변경 요청의 공통 폼은 `request.state.form`에서 읽으며 CSRF 검증 실패는 403이다. 로컬 실행에도 HTTPS가 필요하다. [인증 스키마](../migrations/002_ingestion_queue.sql) · [로컬 실행](deployment.md#로컬-실행) · [HTTP 계약](api-rules.md)

## 변경할 때 찾아볼 곳

- 로그인 HTML과 오류 응답은 [로그인 템플릿](../src/callops/auth/templates/login.html)과 [인증 라우트](../src/callops/auth/routes.py)에서 확인한다.
- 허용 호스트, 쿠키, 본문 제한과 공통 헤더는 [앱 조립](../src/callops/web.py)에서 확인한다. 공개 HTTPS의 접근 경계는 [홈서버 운영 문서](../docs/home-server-deployment.md)를 함께 확인한다.
- 변경 검증은 [인증 회귀 검증 스킬](../skills/callops-auth-check/SKILL.md), 설계 제약은 [인증 결정과 구현 제약](../memory/auth.md)을 참고한다.
