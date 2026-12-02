# 별표 목 행 색인과 GPU 재색인

2026-12-02 기준. 별표 1의 목 행 검색을 위해 상위 호 제목을 **색인용 텍스트에만** 붙인다. 청크 원문, 인용문, 청크 ID와 출처 위치는 바꾸지 않는다. BM25 토큰 캐시와 dense 색인 버전은 새 문맥 형식(`ctx-v2-annex-heading`)으로 구분한다. 기존 dense 색인은 새 fused 검색 구성에 사용할 수 없다.

## GPU 환경에서 실행

저장소 코드와 `data/data_chunking/text_chunks.jsonl`, `data/document_registry.csv`, `data/document_status.csv`, 원문 파일이 함께 있어야 한다. 모델 `nlpai-lab/KURE-v1`의 고정 revision도 로컬에 준비한다. 아래 명령은 이 작업에서 **실행하지 않았다**.

```bash
uv run python -c "import torch; assert torch.cuda.is_available(), 'CUDA unavailable'"
uv run python -m scripts.build_dense_index --full --allow-long-run --device cuda --batch-size 32 --shard-size 2048
```

두 번째 명령이 출력한 `index:` 경로의 마지막 폴더명이 dense index version이다. `--allow-long-run`은 기존 CPU smoke benchmark가 없을 때 전체 색인 시간 제한 검사를 건너뛰는 옵션이다. 이 옵션은 색인 검증을 생략하지 않는다.

## 색인 후 검색 확인

```bash
uv run python -m scripts.verify_violation_labels --retriever fused --index-version <dense-index-version>
```

검사는 위반라벨 원문 L01~L06·L08·L09·L10을 `GENERAL_FOOD`, 필터 없음, 법령 상위 5건으로 조회한다. 각 코드 후보의 상위 5건 포함 여부를 출력하고, L08은 별표 1 R034, L09는 R037의 정확한 청크 도달 여부도 확인한다. 출력 JSON은 `data/data_evaluation/retrieval_poc_runs/label_recall_after_gpu.json`에 저장된다. 이 검사는 검색 재현율만 확인하며 위반 라벨을 승인하지 않는다.
