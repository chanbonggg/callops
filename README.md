# CallOps

갤럭시로 업무 전화를 받는 1인 사업자가 약속과 요청을 다시 확인하고 일정에 반영하는 웹 서비스입니다. 홈서버가 녹음을 수신하고 사용자가 업무로 분류한 통화만 데스크톱 GPU에서 전사·분석합니다. 사적으로 분류하면 서버 사본을 삭제하고 휴대전화 원본은 유지합니다.

## 확정된 원칙

- 미분류·사적 통화는 전사와 AI 분석 대상에서 제외합니다. 홈서버의 파일 정리는 갤럭시 원본에 영향을 주지 않습니다.
- 통화 분석과 일정·할 일 등록은 각각 승인을 받습니다. 후속 통화에서 약속이 바뀌면 원래 일정과 새 시각을 보여주고 승인 후 기존 일정을 갱신합니다.
- 업무 원음은 30일, 전사·분석 결과는 각각 90일간 보관합니다. 실제 녹음, 전사, 인증 정보와 DB 백업은 저장소 밖에서 관리합니다.

## 서비스 확인

[CallOps 웹](https://callops.finel.co.kr/)에 최종보고서의 평가 계정으로 로그인합니다.

1. 가람장비 통화 상세에서 전사와 요약을 확인합니다.
2. 통화에 질문하기에서 “가람장비에 보내기로 한 자료는 뭐야?”라고 묻고 근거 발화와 원음을 확인합니다.
3. “다온정밀 시운전 일정이 언제에서 언제로 바뀌었어?”라고 묻고 내부 캘린더에서 변경된 일정을 확인합니다. 기존 약속은 사용자가 변경 후보를 승인할 때 갱신됩니다.

## 처리 흐름

갤럭시에서 FolderSync가 Tailscale을 통해 SFTP로 녹음을 전송합니다. 홈서버는 수신을 마친 파일의 형식과 해시를 검사하고 중복을 걸러냅니다. 업무 승인 후 GPU 워커가 음성을 전사하고 요약과 일정·할 일 후보를 생성합니다.

통화에 질문하면 BGE-M3가 질문을 벡터로 변환합니다. 서버는 거래처와 기간 조건을 적용해 pgvector에서 관련 전사 구간을 찾습니다. Qwen이 생성한 답변의 인용이 검색 결과에 속하는지 서버가 확인합니다. 사용자는 인용 구간의 전사와 원음을 대조할 수 있습니다.

## 코드 구성

- src/callops — Starlette 웹 서버, Jinja2 화면, 통화 분류, 전사 검색, 질문, 일정·할 일 관리
- ai-worker/app — Whisper large-v3 전사, Qwen3 8B 분석과 답변, BGE-M3 임베딩
- ai-worker/prompts — 워커가 실행 중 사용하는 모델 지시문
- migrations — PostgreSQL 스키마와 pgvector 검색 인덱스 관련 변경
- deploy/server — 서버 이미지, DB 초기화와 수신 서비스 구성
- scripts, tests, ai-worker/tests — 실행 도구와 테스트

## 서버 실행

Python 3.12와 pgvector를 설치한 전용 PostgreSQL을 준비합니다. deploy/server/bootstrap.sql 및 init-roles.sh에서 DB 역할 구성을 확인할 수 있습니다. .env.example은 환경 변수 예시이며 프로그램이 자동으로 읽지 않습니다. 데이터 루트는 소스 폴더 밖에 둡니다.

1. 프로젝트 루트에서 `python -m pip install -r requirements.txt`를 실행합니다.
2. 서버와 마이그레이션 환경 모두에 저장소 밖의 절대 경로를 CALLOPS_DATA_ROOT로 지정합니다. 마이그레이션 전용 환경에 CALLOPS_MIGRATION_DATABASE_URL을 설정하고 `python scripts/manage.py migrate`를 실행합니다.
3. 웹 실행 환경에는 앱용 CALLOPS_DATABASE_URL, CALLOPS_DATA_ROOT, CALLOPS_OWNER, CALLOPS_PASSWORD_HASH(scrypt), CALLOPS_SESSION_SECRET과 CALLOPS_WORKER_TOKEN(각각 32자 이상)을 설정합니다. `python scripts/manage.py check`로 연결을 확인합니다.
4. `python scripts/manage.py serve --cert <인증서 경로> --key <개인키 경로>`로 HTTPS 서버를 실행합니다.

## GPU 워커

WSL2 또는 Linux의 별도 Python 환경에서 NVIDIA GPU, CUDA, Ollama와 로컬 모델 파일을 준비합니다. 서버와 동일한 CALLOPS_WORKER_TOKEN을 설정합니다. 모델 기반 질문에는 서버에서 `CALLOPS_ENABLE_RAG=1`과 `CALLOPS_REAL_WORKER_ID=desktop`을 설정합니다. 로컬 serve 명령은 127.0.0.1:8443에 바인딩됩니다. 별도 장비에서 워커를 실행하면 해당 장비가 접속할 수 있는 HTTPS 주소와 인증서를 지정합니다.

```bash
cd ai-worker
python -m pip install -r requirements-d1.txt
python -m app.worker --help
```

실행 예시의 서버 주소와 인증서, 데이터 및 모델 경로는 설치 환경에 맞춥니다.

```bash
python -m app.worker --server https://127.0.0.1:8443 --ca-file /path/to/server.crt --root ~/callops-runtime/worker --whisper-model /path/to/large-v3 --ollama-models /path/to/ollama/models
```

## 검증

Git 작업 폴더의 루트에서 Python 3.12로 다음 명령을 실행합니다. 첫 번째 명령은 저장소와 검사 도구를 확인합니다. 두 번째 명령은 서버 의존성과 pgvector가 설치된 PostgreSQL을 사용해 임시 DB에서 P1~P3 통합 검사를 수행합니다.

```text
python scripts/check.py
python scripts/test_postgres.py --pg-bin <PostgreSQL-bin-경로> --phase P3
```

워커 의존성을 설치한 환경에서 프로젝트 루트로 돌아와 `python -m unittest discover -s ai-worker/tests -v`로 모의 검사를 실행할 수 있습니다. 저장소 검사 도구는 Git 작업 폴더에서 실행합니다.
