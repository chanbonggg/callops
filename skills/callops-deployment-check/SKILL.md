---
name: callops-deployment-check
description: Verify CallOps deployment configuration, PostgreSQL migrations and roles, HTTPS entry points, and home-server receive and maintenance processes before or after an authorized deployment.
---

# CallOps 배포 점검

1. [실행 구성](../../context/deployment.md)과 [운영 적용 절차](../../docs/home-server-deployment.md#서버에서-적용-및-확인)를 확인한다. 변경된 이미지, 마이그레이션, 런타임 설정, 프록시·VPN·SFTP 중 점검 대상이 어디인지 정한다.
2. 로컬에서 `python scripts/check.py`를 실행한다. 설정·DB 역할 변경은 임시 pgvector PostgreSQL에서 P1을, 제품 동작까지 바뀌면 관련 제품 단계 검사도 실행한다. 적용 전 Compose는 `config --quiet`로 확인해 해석된 비밀값을 출력하지 않는다. [검사 환경](../../docs/harness.md#실행)
3. 승인된 배포에서는 기존 DB와 데이터 경로, 필요한 백업 범위를 확인한 뒤 DB 준비 → 별도 역할의 마이그레이션 → 웹 기동 → 수신·정리 서비스 확인 순서를 따른다. 시작 실패는 DB 연결·TLS, 역할, 마이그레이션 파일명·해시, 앱 설정과 파일 복구 순서로 확인한다.
4. 적용 결과를 필요한 경로에서 확인한다.
   - **DB와 웹** · Compose 상태, 앱 역할의 `manage.py check`, 운영 경로의 HTTPS 로그인과 미인증 보호 경계를 확인한다.
   - **수신과 정리** · 컨테이너 실행 상태와 최근 명령 결과를 함께 본다. 합성 파일의 수신·웹 표시, 정리 작업의 최근 성공과 보류 상태를 확인한다. [통화 점검](../callops-calls-check/SKILL.md)
   - **워커와 외부 연동** · 워커 변경이 포함되면 readiness와 합성 처리 결과를 확인한다. 푸시 시험이 포함되면 격리 토픽을 쓴다. [처리·워커 점검](../callops-processing-check/SKILL.md) · [알림 점검](../callops-notifications-check/SKILL.md)
5. 적용한 코드 버전과 DB 마이그레이션, 실제로 확인한 경로, 대기 중인 실패를 보고한다. 환경 파일과 인증 토큰, 실기기 원문은 결과에서 제외한다.
