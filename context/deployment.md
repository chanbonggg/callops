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

## 적용 순서와 상태 확인

1. Compose 설정과 이미지 빌드를 확인하고, 기존 DB를 변경할 때는 운영 절차의 백업과 볼륨 보존 범위를 확인한다.
2. DB를 먼저 기동한다. PostgreSQL healthcheck는 앱 역할의 TLS 연결과 `SELECT 1`을 확인한다. 확장 준비와 마이그레이션은 별도 역할로 실행한다.
3. 웹을 시작하면 현재 체크아웃의 마이그레이션 파일명·해시와 DB에 기록된 목록이 일치해야 한다. 이후 파일 복구를 거쳐 요청을 받는다. 웹 healthcheck는 앱 역할·스키마 준비 검사와 컨테이너 내부의 HTTPS `/login` 응답을 확인한다.
4. 수신과 정리는 별도 서비스다. `receive`는 SFTP 완료 파일을 가져오고, `maintenance`는 만료·사본 복구와 처리 임대 회수를 수행한다. 두 서비스의 명령 실행 결과와 실제 웹 반영을 각각 확인한다.
5. 공개 HTTPS, VPN, SFTP의 접속 경로를 확인한다. 워커의 실제 작업 수락은 별도의 합성 입력 시험에서 확인한다.

[홈서버 적용 순서](../docs/home-server-deployment.md#서버에서-적용-및-확인) · [Compose 구성](../deploy/server/compose.yaml) · [DB 준비 검사](../src/callops/db.py) · [배포 점검 스킬](../skills/callops-deployment-check/SKILL.md)

## 데스크톱 워커

`ai-worker/`는 서버와 별도의 [D1 의존성](../ai-worker/requirements-d1.txt)을 사용한다. WSL에서 모델 경로, 워커 작업 디렉터리, 서버 인증서 검증에 쓸 CA 등을 지정해 실행한다. 모델 질문은 서버에서 RAG를 활성화하고 실제 결과를 제출할 워커 ID를 지정해야 활성화된다. [워커 실행](../ai-worker/README.md#d5-워커-실행--wsl-데스크톱) · [서버 활성화 조건](../src/callops/web.py)

## 데이터와 복구

DB 볼륨과 서버 데이터 디렉터리, 배포 설정·인증서, 워커 사본은 보관 위치와 복구 경계가 각각 다르다. DB에는 업무 상태와 파일 참조가 있고 음성과 산출물은 데이터 디렉터리에 있다. DB만 복원하면 파일 참조의 실제 존재를 시작 시 복구 경로에서 확인해야 한다. 정기 백업 범위와 장애별 복구 기준은 제품 계약 및 운영 기록에서 확인한다. [복구 기준](../docs/01-project.md#백업-보류-상태에서의-복구-구분) · [통화 복구 구현](../src/callops/calls/service.py) · [배포 결정과 구현 제약](../memory/deployment.md)
