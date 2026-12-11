# 기술 결정과 구현 제약

## 변경 시 유지할 결정

- 통화의 업무 승인, 전사·분석 작업, 일정·할 일 후보의 승인은 서로 다른 상태 전이다. 모델의 추출 결과는 근거가 연결된 후보로 저장하고 웹에서 별도로 결정한다. [업무 분류](../src/callops/calls/service.py) · [일정 후보](../src/callops/schedule/service.py) · [할 일 후보](../src/callops/task_candidates.py)

## 현재 구현의 범위

- RAG 통합 테스트의 데스크톱 워커 프로세스 왕복은 POSIX에서 실행한다. Windows의 서버 테스트 결과를 그 경로의 실행 결과로 기록하지 않는다. [RAG 통합 테스트](../tests/p3/test_rag.py)
