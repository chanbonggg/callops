---
name: callops-search-check
description: Diagnose missing CallOps transcript search hits, stalled questions, or invalid citations and verify keyword, lexical question, and pgvector RAG changes on synthetic data.
---

# CallOps 검색·질문 점검

1. [검색과 통화 질문](../../context/search.md)에서 재현 경로를 확인한다. `/search`의 키워드, `/questions`에서 즉시 반환되는 기본 질문, UUID 상태 페이지로 이동하는 RAG 질문은 서로 다른 경로다.
2. **결과 누락** · 업무 승인, 최신 전사의 가용 상태와 만료, 상대 필터, 한국 날짜와 실제 통화 시각을 확인한다. 키워드는 개별 발화에 모든 검색어가 들어가는지, 최근 50건·16 MiB 한도 또는 읽기 실패 표시가 있는지 본다.
3. **RAG 대기 또는 실패** · 색인 준비와 워커 대기를 먼저 구분한다. 설정과 지정 워커의 readiness에서 RAG 계약 버전을 확인하고, 전사 색인 준비·실패, 질문의 15분 기한, 근거 없음 보류, 컨텍스트 한도 오류를 대조한다. 색인 실패나 한도 초과를 재현할 때는 범위를 좁힌 합성 질문과 비교한다. [연동 계약](../../docs/rag-worker-contract.md) · [처리·워커 점검](../callops-processing-check/SKILL.md)
4. **인용 문제** · 통화 ID·전사 산출물 ID·구간 ID를 대조한다. 원음 만료와 전사 만료를 나눠 확인하고, RAG는 표시에 없는 입력 근거가 철회돼도 답변을 숨기는지 시험한다.
5. [하네스](../../docs/harness.md#실행)의 임시 PostgreSQL로 P3를 실행한다.

   ```text
   python scripts/test_postgres.py --pg-bin "<PostgreSQL bin 경로>" --phase P3
   ```

   - **검색·기본 질문** · 인증·CSRF, 한국 날짜 경계, 손상·만료 전사 제외, 원본 구간 링크, 모호한 질문과 근거 철회를 확인한다. [전사 조회 통합 검사](../../tests/p3/test_transcript_views.py)
   - **RAG** · 필터를 벡터 순위 전에 적용하는지, 여러 통화의 인용과 원본 만료, 무근거 보류, 색인·답변 단계와 기한을 확인한다. POSIX 워커 왕복의 실행 여부는 따로 기록한다. [RAG 통합 검사](../../tests/p3/test_rag.py)
   - **품질 조정** · [개발 평가](../../ai-worker/README.md#d4-검색-평가)에서 조정하고 설정과 해시를 고정한 뒤 최종 세트를 실행한다.
