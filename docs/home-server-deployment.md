# 홈서버에서 CallOps 실행

## 접속

Tailscale을 연결하고 `https://<홈서버 VPN 호스트>:8443/login`을 연다. 브라우저에서 처음 접속하기 전에 서버의 `~/.config/callops/web-ca.crt` 공개 인증서를 SSH로 받아 사용자 신뢰 저장소에 등록한다. Windows PowerShell에서는 다음 명령을 사용한다.

```powershell
scp my-server:/home/chan/.config/callops/web-ca.crt .\callops-web-ca.crt
certutil -user -addstore Root .\callops-web-ca.crt
```

소유자 로그인에는 현재 운영 계정을 사용한다. 서버의 기존 `login.txt`는 이전 계정 정보다. CallOps 웹 세션은 HTTPS를 사용하고, PostgreSQL은 Compose 내부 네트워크에서 TLS와 역할 인증으로 접속한다.

## 운영 경로

| 항목 | 서버 위치 |
|---|---|
| 소스와 Compose | `/home/chan/callops`, [Compose 구성](../deploy/server/compose.yaml) |
| 비밀값과 인증서 | `/home/chan/.config/callops` |
| CallOps 파일 | `/home/chan/.local/share/callops` |
| PostgreSQL | Docker 볼륨 `callops_database` |
| 웹과 보관 관리 | `callops-web-1`, `callops-maintenance-1` |

마이그레이션 컨테이너만 `migration.env`를 받는다. 웹과 보관 관리 컨테이너는 앱용 DB 역할을 사용한다. 보관 관리 컨테이너는 약 5분마다 기존 `maintain` 명령을 실행한다.

## 서버에서 적용 및 확인

기존 PostgreSQL 18 Alpine 이미지와 같은 기반에서 pgvector 0.8.7을 빌드한다. 운영 DB를 갱신할 때는 사용 중인 볼륨을 유지하고 기존 DB를 백업한다. 신규 DB는 초기화 단계에서 확장을 등록한다. 기존 DB는 DB 관리 계정으로 `callops` 스키마에 확장을 등록한 뒤 앱 마이그레이션을 실행한다.

```bash
cd /home/chan/callops
callops_compose() {
  docker compose --env-file /home/chan/.config/callops/compose.env -f deploy/server/compose.yaml "$@"
}
callops_compose config --quiet
callops_compose build db web
callops_compose up -d --wait --wait-timeout 90 db
callops_compose exec -T -u postgres db psql -U postgres -d callops -v ON_ERROR_STOP=1 \
  -c 'CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA callops'
callops_compose run --rm --no-deps migrate
callops_compose --profile sftp up -d --no-build --pull never --wait --wait-timeout 120 web maintenance receive sftp
callops_compose ps
callops_compose logs --tail 20 maintenance
```

적용 전 `git status --short`로 서버 배포 설정을 확인한다. 웹 연결 문제가 생기면 Tailscale 상태와 사용 중인 주소를 확인하고, 운영 인증서 및 비밀값은 기존 설정 디렉터리에 보관한다. 이 배포의 접속·운영 검증 범위는 [진행 체크리스트](progress-checklist.md)에 기록한다.

VPN과 HTTPS로 최신 데스크톱 워커를 연결한 시험에서 준비 응답과 결과 수락을 확인한다. 모델 질문을 켤 때 `web.env`에 지정 워커 ID인 `CALLOPS_REAL_WORKER_ID`와 `CALLOPS_ENABLE_RAG=1`을 설정한다. [서버 질문 흐름](p2-p3-server.md#pgvector와-질문-워커)

## 갤럭시에서 홈서버로 직접 받기

갤럭시의 FolderSync는 Tailscale을 통해 홈서버의 수신 폴더로 녹음을 단방향 전송한다. 파일은 자동으로 [CallOps 웹](https://callops.finel.co.kr/)에 미분류로 올라온다. 웹에서 업무로 지정하면 AI 작업 대기열에 들어간다. 운영 GPU 워커를 지정하고 연결하는 작업은 별도로 진행한다.

### 갤럭시가 생기면

1. 통화 녹음이 지원되는 모델·지역 설정인지 확인하고 Tailscale에 연결한다. 처음에는 원본 녹음 폴더 대신 개인정보 없는 시험 파일을 넣을 폴더를 만든다.
2. FolderSync에 SFTP 계정을 추가한다. 아래 호스트 키 지문 중 앱이 표시하는 키 종류를 대조한다. [FolderSync SFTP 계정 설정](https://foldersync.io/docs/help/fileprotocols/)

   | 항목 | 값 |
   |---|---|
   | 호스트 | `chanserver.tail4b62d3.ts.net` |
   | 포트 | `2222` |
   | 사용자 | `callops-upload` |
   | 원격 폴더 | `/` |
   | 비밀번호 | 홈서버 `~/.config/callops/sftp-upload-password` |
   | ED25519 지문 | `SHA256:OMEjPH3WdGar8dRlnSmTk+DQYAbxOwrIyb6E0M4ppu0` |
   | ECDSA 지문 | `SHA256:AggvMl8MFbFCvM+HO/Mb9ZeOPrhy1pARx1EPSXQG6Jk` |
   | RSA 지문 | `SHA256:KAWnC/qKjjridfZmKQRojiElJr0gtDi91i9gPGt4CEc` |

   서버 비밀번호는 PC의 본인 터미널에서 확인할 수 있다.

   ```powershell
   ssh my-server "cat /home/chan/.config/callops/sftp-upload-password"
   ```

3. 폴더 페어 방향을 **원격 폴더로** 지정한다. **임시 파일 방식**, **수정된 소스만 다시 전송**을 켠다. **원본 파일 이동**, **삭제 동기화**, **하위 폴더 동기화**를 끄고 예약 동기화를 설정한다. 서버는 WAV, M4A, MP3, AMR만 수신한다. [FolderSync 폴더 페어 설정](https://foldersync.io/docs/help/folderpairsettings/) · [예약 설정](https://foldersync.io/docs/help/scheduling/)
4. 시험 파일 하나가 잠금 상태에서도 전송되고 웹 목록에 한 번 표시되는지 확인한다. 웹에서 사적으로 분류해 홈서버 사본을 정리한 뒤 기기 원본이 남는지 확인한다. 이 시험과 통화 중 파일의 완성 시점 확인을 거쳐 실제 폴더에서 설치 이후에 생성된 새 녹음부터 연결한다.

### 서버 운영

- `sftp` 서비스는 Tailscale IP의 2222에서 전송을 받는다. 전용 계정은 `sftp-drop`만 볼 수 있고 서버 사본을 내려받을 수 없다. 초기 구성은 [SFTP 계정 설정 스크립트](../deploy/server/configure_sftp.py)로 재현한다. 스크립트는 `sftp.env`와 `sftp-upload-password`를 사용한다. SFTPGo 관리 API는 서버의 `127.0.0.1:18085`에만 열린다.
- SFTPGo는 업로드 성공 시에만 임시 이름을 최종 이름으로 전환한다. 최대 500MiB 파일과 수신 폴더 기준 2GiB·300개 한도를 적용한다. 수신기에서 폴더를 비운 뒤 SFTPGo가 시간마다 사용량을 다시 센다. [SFTPGo 원자적 업로드](https://docs.sftpgo.com/enterprise/config-file/#upload_mode-flags)
- `receive` 서비스는 약 15초마다 완료 이름을 확인하며 클라이언트의 속성 설정을 위해 10초 유예한다. 파일을 내부 수신함으로 옮기고 해시·형식·길이를 검증한다. DB가 응답하지 않으면 전송 폴더에서 대기한다. 전화기의 원본은 별도다.
- 신규 전송을 멈출 때는 `callops_compose --profile sftp stop sftp`를 실행한다. 전송과 자동 등록 재개는 `callops_compose --profile sftp up -d sftp receive`로 한다.

## 푸시 보관 상태

사용자는 웹 확인 방식을 선택했다. CallOps n8n 워크플로우, 전용 ntfy 및 HTTPS 8445 경로는 중지했다. 분류·검토 푸시의 격리 및 운영 검증 기록은 [진행 체크리스트](progress-checklist.md#공용-n8n과-callops-알림-완료-체크리스트)에 있다.
