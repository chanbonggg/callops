# 실행과 배포 구성

## 로컬 실행

- 서버는 Python 3.12 환경에서 [requirements.txt](../requirements.txt)를 설치해 실행한다. `scripts/manage.py`가 `src/`를 모듈 경로에 추가한다. [.env.example](../.env.example)은 환경변수 목록의 예시다. 설정은 실행할 프로세스의 환경에 주입한다. [설정 로더](../src/callops/config.py) · [관리 명령](../scripts/manage.py)
- `CALLOPS_DATA_ROOT`는 저장소와 겹치지 않는 절대 경로다. 앱은 `CALLOPS_DATABASE_URL`, 마이그레이션은 `CALLOPS_MIGRATION_DATABASE_URL`을 읽는다. 루프백 외 DB 호스트에는 `sslmode=verify-full`을 사용한다. [DB와 역할 준비](../docs/p1-foundation.md) · [설정 검증](../src/callops/config.py)
- 웹은 소유자 ID, Werkzeug scrypt 비밀번호 해시, 세션 비밀값과 워커 토큰을 요구한다. `python scripts/manage.py serve --cert <인증서> --key <개인키>`는 루프백 `127.0.0.1:8443`에서 HTTPS로 실행한다. [앱 시작 조건](../src/callops/web.py) · [로컬 HTTPS 안내](../docs/p2-p3-server.md#로그인-화면)

## 서버 컨테이너

[Compose 구성](../deploy/server/compose.yaml)은 다음 서비스를 정의한다. Compose 변수와 인증서, 역할별 환경 파일, 데이터 디렉터리는 실행 환경에서 제공한다. 실제 실행 순서는 [홈서버 운영 문서](../docs/home-server-deployment.md)를 따른다.

| 서비스 | 구성 |
|---|---|
| `db` | PostgreSQL 18 기반 이미지에 pgvector를 빌드해 넣는다. DB 데이터는 Compose 볼륨에 저장하며 DB 포트는 호스트에 게시하지 않는다. [DB Dockerfile](../deploy/server/postgres.Dockerfile) |
| `migrate` | `migration` 프로필에서 `manage.py migrate`를 실행한다. 별도 `migration.env`를 받는다. |
| `web` | DB가 준비되면 Uvicorn으로 HTTPS를 제공한다. 호스트 VPN IP의 8443 포트와 외부 `proxy-shared` 네트워크에 연결되며 허용 호스트를 검사한다. [앱 Dockerfile](../deploy/server/Dockerfile) · [서버 시작점](../deploy/server/serve.py) |
| `maintenance` | 웹이 준비된 뒤 `manage.py maintain`을 실행한다. 각 실행이 끝나면 300초를 기다렸다가 반복한다. |
| `sftp` | `sftp` 프로필에서 Tailscale IP의 2222 포트로 녹음을 받는다. 수신 전용 폴더와 계정을 사용한다. |
| `receive` | `sftp` 프로필에서 `manage.py receive`를 반복해 완료 파일을 자동 등록한다. |

운영에서는 사용자가 웹을 직접 확인한다. 선택 기능인 푸시를 시험할 때는 공용 n8n에 워크플로우를 비활성 상태로 가져와 전용 credential과 시험 토픽을 사용한다. [C4 연동 계약](../docs/01-project.md#c4--공용-n8n에-callops-알림-연결)

## 데스크톱 워커

`ai-worker/`는 서버와 별도의 [D1 의존성](../ai-worker/requirements-d1.txt)을 사용한다. WSL에서 모델 경로, 워커 작업 디렉터리, 서버 인증서 검증에 쓸 CA 등을 지정해 실행한다. 모델 질문은 서버에서 RAG를 활성화하고 실제 결과를 제출할 워커 ID를 지정해야 활성화된다. [워커 실행](../ai-worker/README.md#d5-워커-실행--wsl-데스크톱) · [서버 활성화 조건](../src/callops/web.py)
