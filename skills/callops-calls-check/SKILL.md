---
name: callops-calls-check
description: Diagnose CallOps recording intake gaps and duplicates, and verify changes to call classification, audio or transcript access, and retention cleanup.
---

# CallOps 통화 점검

## 수신 누락·중복

1. 합성 녹음 한 건으로 재현한다. 실기기 연결을 점검할 때는 FolderSync의 실행 이력과 전송 방향, Tailscale 연결, 전송 결과부터 확인한다. 시험 파일 또는 휴대전화 원본을 옮기거나 삭제하는 설정은 끈다. [갤럭시 연결 절차](../../docs/home-server-deployment.md#갤럭시에서-홈서버로-직접-받기)
2. 전송 성공 후 웹에 안 보이면 수신 서비스 상태, SFTP 최종 이름 게시 여부, 완료 이름의 유예 시간, DB 연결, 수신기의 accepted·rejected 집계를 순서대로 확인한다. DB가 응답하지 않으면 수신기는 파일을 내부 수신함으로 옮기기 전에 중단한다. 유예 시간이 지난 뒤에도 누락되면 확장자·형식 검사와 미분류·삭제 상태를 확인한다.
3. accepted가 늘고 목록이 그대로라면 동일 SHA-256의 수신인지 먼저 확인한다. 새 수신 기록이 기존 녹음에 연결될 수 있다. 기존 녹음이 사적으로 제외됐거나 만료·삭제됐다면 재수신분은 정리 대상으로 들어갈 수 있다. 수신 집계, 웹 목록, 정리 상태를 각각 확인한다. [수집 구현](../../src/callops/calls/service.py)

## 로컬 회귀 검증

저장소 루트에서 별도 임시 PostgreSQL과 합성 파일을 사용한다. [하네스 실행](../../docs/harness.md#실행)

```text
python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P2
python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
```

- **P2 수신·분류** · 완료 전 파일과 잘못된 형식 거부, 동일 콘텐츠의 중복 방지, 상대·시각 저장, 업무 승인 후 최초 STT 한 건, 미분류·사적 통화는 AI 호출 0회, 사적 정리 후 새 파일과 전화기 원본 보존을 확인한다. [수신](../../tests/p2/test_receive.py) · [수집·분류](../../tests/p2/test_ingestion.py) · [통화 정보](../../tests/p2/test_recording_metadata.py)
- **P3 재생·보관** · 형식별 재생, 업무 승인 인용 구간의 경계, 원음만 만료됐을 때 유효 전사의 유지, 산출물별 만료, 파일 삭제 실패 후 재시도와 워커 확인 대기를 확인한다. 만료는 주입된 시계로 넘긴다. [오디오](../../tests/p3/test_audio_formats.py) · [전사·인용](../../tests/p3/test_transcript_views.py) · [만료·삭제](../../tests/p3/test_retention.py)
- **삭제가 멈춘 경우** · 통화 전체, 원음, 개별 산출물 중 어느 상태가 대기 중인지부터 구분한다. 서버 파일 삭제 실패, 같은 이름에 새 콘텐츠가 들어온 경우, 워커 사본 미확인을 확인한다. 상태를 강제로 완료 처리하거나 파일을 수동 삭제하면 이 경로를 검증할 수 없다. [보관 상태](../../context/database.md#파일과-보관-상태)
