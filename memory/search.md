# 검색과 질문 결정

- **검색 범위는 순위 계산보다 먼저 정한다.** 거래처·한국 날짜·업무 승인·전사 가용성을 후보 단계에서 검사한다. 기본 발췌는 잠금 밖에서 순위를 매긴 뒤 최신 전사인지 재확인한다. 검색 방식을 변경해도 필터 밖 통화나 오래된 전사가 근거에 섞이지 않는지 검증한다. [후보 쿼리](../src/callops/search/service.py) · [발췌 검색](../src/callops/search/retrieval.py)
- **RAG의 근거 철회는 답변에 표시된 인용보다 넓다.** 모델은 인용하지 않은 입력도 사용했을 수 있으므로 입력에 포함된 전사 전체를 기준으로 질문 작업·결과를 무효화한다. 원음만 만료되면 유효한 텍스트 인용을 유지한다. [권한과 사본 계약](../docs/rag-worker-contract.md#권한사본) · [근거 검사](../src/callops/processing/rag.py)
- **임베딩 호환성은 모델 해시·차원·조각 버전의 조합으로 판단한다.** 현재 스키마는 1024차원과 범위 필터 뒤 코사인 거리 정렬을 사용하며 벡터 ANN 인덱스는 없다. 모델 또는 구간 묶음을 변경할 때는 워커 출력, 서버 검증, 기존 색인 재구성을 함께 검토한다. [RAG 스키마](../migrations/013_call_rag.sql) · [검색 구현](../src/callops/processing/rag.py) · [워커 임베딩](../ai-worker/app/rag.py)
- **품질 조정과 최종 평가는 분리한다.** 검색·인용 기준은 합성 개발 세트로 조정하고 설정과 코드가 고정된 뒤 최종 세트에서 평가한다. [개발 자료](../tests/fixtures/rag-development.json) · [최종 자료](../tests/fixtures/rag-final.json) · [평가 절차](../ai-worker/README.md#d4-검색-평가)
