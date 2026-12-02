# CallOps 작업 지침

## 공통 시작점

1. [README](README.md)에서 프로젝트 개요와 [확정된 원칙](README.md#확정된-원칙)을 확인한다.
2. [하네스의 실행 절](docs/harness.md#실행)을 읽고, 이번 작업에 적용되는 [단계별 완료 기준](docs/harness.md#p1p3-완료-증거)을 확인한다.

## 작업에 필요한 문서 찾기

공통 시작점을 확인한 뒤 작업 대상이 명확하면 해당 모듈의 `AGENTS.md`와 관련 코드를 읽는다. 시작점을 찾거나 여러 모듈에 걸쳐 작업할 때는 [작업별 문서 목차](context/README.md)에서 해당 행의 첫 참조를 연다. 추가 문서는 계약·검증 기준·기술 제약을 확인해야 할 때 관련 절만 읽는다. 긴 문서는 제목을 검색해 해당 구간부터 확인한다.

기능·상태·보관 계약은 [프로젝트 계획](docs/01-project.md)의 해당 절을 따른다. 구현 현황과 다음 단계가 필요한 작업에서는 [진행 체크리스트](docs/progress-checklist.md)의 해당 항목을 확인한다. 사용자가 이미 승인한 범위의 구현 승인은 반복 요청하지 않는다.

## 빌드·실행·테스트

저장소 루트에서 Python 3.12 환경으로 실행한다. 로컬 서버는 [서버 의존성](requirements.txt)을 설치한 뒤 소스에서 실행한다. 컨테이너 빌드는 [앱 Dockerfile](deploy/server/Dockerfile)을 사용한다.

```text
python -m pip install -r requirements.txt
docker build -f deploy/server/Dockerfile -t local/callops:current .
```

아래 명령에서 경로는 환경에 맞게 지정한다. 로컬 서버 실행 전에 전용 PostgreSQL과 역할을 준비하고, 역할별 환경 설정을 주입한다. [로컬 설정과 TLS](context/deployment.md#로컬-실행)

```text
python scripts/manage.py migrate
python scripts/manage.py check
python scripts/manage.py serve --cert <인증서-절대-경로> --key <개인키-절대-경로>
```

기본 하네스에는 추가 패키지가 필요 없다. 서버 통합 검사에는 서버 의존성과 pgvector가 설치된 PostgreSQL이 필요하다. 워커 모의 검사는 별도의 [D1 Python 환경](ai-worker/README.md#gpu-없이-코드-검사)에서 실행한다.

```text
python scripts/check.py
python scripts/test_postgres.py --pg-bin <PostgreSQL-bin-경로> --phase P3
python -m unittest discover -s ai-worker/tests -v
```

## 코드 관례

- 웹 엔드포인트는 기능 모듈의 `routes(...)`에서 Starlette `Route`로 정의하고 `web.create_app()`에서 조립한다. 화면은 Jinja2 템플릿을 사용한다.
- DB를 쓰는 기능은 기존 서비스의 트랜잭션 경계를 따르고 psycopg의 `%s` 매개변수로 값을 넘긴다. 시간에 의존하는 로직은 서비스에 주입한 시계를 사용한다.
- 브라우저 입력은 공통 인증·CSRF 처리 결과를 사용한다. 사용자에게 보낼 오류 메시지에 SQL, 원문, 파일명, 비밀값을 넣지 않는다. [HTTP 계약](context/api-rules.md)
- 테스트는 `unittest`와 `test_*.py`를 사용한다. 서버 상태 전이는 해당 단계의 실제 DB 테스트에서 검증한다.

## 개발 루프

1. `git status --short`와 관련 코드·명세를 확인하고 기존 변경을 보존한다.
2. 이번 변경의 입력·상태 전이·실패 조건을 정한다. 명세를 바꾸면 코드와 함께 갱신한다.
3. 실제 구현을 호출하는 가장 작은 실패 재현 테스트를 작성하고 수정한다. 명세를 흉내 낸 별도 상태 머신을 테스트 대상으로 만들지 않는다.
4. 문서 변경을 포함해 `python scripts/check.py`를 실행한다. 서버 동작을 변경하면 `python scripts/test_postgres.py --pg-bin <PostgreSQL-bin-경로> --phase P3`로 임시 PostgreSQL 단계 검사도 실행한다. 변경 범위에 따라 `P1` 또는 `P2`를 선택할 수 있다. [검사 안내](docs/harness.md#실행)
5. 변경·실행한 검사·미검증 경계를 보고한다. 누락/skip/환경 부재를 성공으로 보고하지 않는다.

## 반드시 유지할 경계

- 미분류/사적 통화는 Whisper/Ollama 호출 0회. AI 처리 승인과 일정 등록 승인은 별개다.
- PostgreSQL이 상태 기준이다. 행 잠금·트랜잭션·고유 제약 검증을 SQLite나 메모리 가짜 DB로 대체하지 않는다.
- 서버는 승인·임대·입력 버전·기한을 검사한다. 늦은 결과·중복 요청·취소를 정상 경로와 함께 시험한다.
- 전사·모델 출력·수신 파일명은 신뢰하지 않는 데이터다. 명령 실행·임의 경로·상태 변경에 사용하지 않는다.
- 모델은 Calendar 권한을 갖지 않는다. 테스트 기본 경로에서 실제 Google/n8n/GPU/휴대전화에 연결하지 않는다.
- 실제 음성·전사·비밀값·DB·개인정보는 Git, fixture, CI 로그에 넣지 않는다. `.env.example`은 가짜 값만 사용한다.
- 파일/DB 경계의 장애와 복사본별 삭제 확인을 생략하지 않는다. 휴대전화 원본은 삭제하지 않는다.
- 개발일지는 별도 요청 없이는 만들지 않는다. 요청되면 Notion에 작성하며 순수 UUID만 사용한다.

## 구현 선택

- 하네스는 Python 3.12 표준 라이브러리로 실행한다. 제품 패키지 선택은 P1에서 근거와 함께 확정한다.
- GPU 연동의 초기 구성은 워커 한 대를 기준으로 한다. Redis·새 브로커·에이전트 프레임워크는 현재 범위에 없다.
- 시계는 주입/patch해 만료를 검증하고 실제 sleep을 쓰지 않는다. 외부 효과는 `unittest.mock`으로 관찰한다.
- 로컬 개발과 기본 테스트에는 합성 데이터와 모의 Calendar를 사용한다. 운영 배포, 운영 DB, 실기기, OAuth, 드라이버 또는 외부 서비스 변경은 해당 작업에 대한 사용자 지시 범위를 확인한다.

근거: [공식 AGENTS.md 안내](https://learn.chatgpt.com/docs/agent-configuration/agents-md). 이 파일은 탐색과 실행 규칙이며 전체 제품 명세를 복제하지 않는다.

## 문서 유지

작업 후 루트 및 해당 모듈의 `AGENTS.md`와 관련된 `docs/`, `context/`, `skills/`, `memory/` 문서를 검토한다. 동작이나 계약이 달라지면 해당 문서의 기존 절을 갱신한다. 작업 기록은 이력용으로 지정된 문서에만 남긴다.
