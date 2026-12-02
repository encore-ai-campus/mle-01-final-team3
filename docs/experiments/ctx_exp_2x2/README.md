# 색인 문맥 × 질의 확장 2×2 분리 실험 절차

2026-12-02 작성. 「검색 성능 개선 전·후 비교 보고서」에서 동시에 바뀐 두 요인을 나눠, 각각이 순위에 준 영향을 확인한다.

| 요인 | v1 | v2 |
|---|---|---|
| 색인 문맥 (`ctx`) | `ctx-v1` | `ctx-v2-annex-heading` (별표 목 행에 상위 호 제목 추가) |
| 질의 확장 (`exp`) | `ad-copy-legal-v1` | `ad-copy-legal-v2` (`무첨가`, `최초·1위` 규칙 추가) |

## 왜 커밋을 바꿔가며 돌리지 않는가

- 보고서의 "변경 전" 커밋 `4a8d508`과 "변경 후" 커밋 `ac43aa5` 사이에는 위 두 변경 말고도 개별인정형 평가 범위 작업(`232afb7`, `5a87a68`)이 들어 있다. 이 작업은 `search_evidence.py`, `retrieval_evidence.py`, `fixed_review.py`, `evidence_contract.py`를 바꿨다. 즉 보고서의 전후 비교에는 변경이 세 묶음 섞여 있다.
- 바로 앞 커밋 `a4ee63b^`(`5a87a68`)은 `search_evidence.py`가 아직 없는 `INDEX_TEXT_FORMAT`을 불러오기 때문에 검색 서비스를 띄울 수 없다.
- 그래서 **최신 `main` 코드를 고정**하고, 두 요인만 이 폴더의 패치로 되돌린다. `ac43aa5` 이후 `main`의 검색 코드(`src/retrieval`, `src/supervisor`)는 바뀌지 않았다.

| 패치 | 하는 일 |
|---|---|
| `ctx_v1.patch` | BM25 색인 텍스트에서 별표 상위 호 제목을 빼고(토큰 캐시 키도 `ctx-v1`로 분리), fused 검색이 `ctx-v1` Dense 색인을 받도록 한다 |
| `expansion_v1.patch` | `legal_query_expansion.py`를 `a4ee63b` 이전 상태(v1)로 되돌린다 |

네 조합 모두 패치 적용·되돌리기와 모듈 불러오기, 확장 규칙 버전 전환까지 확인했다. 단 전체 색인으로 검색까지 실행한 것은 아니다.

## 준비물

- 최신 `main` 체크아웃. `src/` 아래에 커밋하지 않은 변경이 없어야 한다(`git status --short src`가 빈 출력).
- 보고서를 만들 때 쓴 Dense 색인 두 개가 `tmp/retrieval/dense/` 아래에 있어야 한다. 폴더 이름이 색인 버전이다.
  - `...-ctx-v1-noparent-meta-...` (변경 전)
  - `...-ctx-v2-annex-heading-noparent-meta-...` (변경 후)
- 보고서 실행 때와 같은 `data/data_chunking/text_chunks.jsonl`(보고서 기록 해시 `1c53c80c5773`). 색인을 불러올 때 청크 파일 해시를 검사한다.

## 실행

bash 기준이다. `verify_violation_labels`는 기대 코드를 하나라도 놓치면 종료 코드 1을 내지만 결과 JSON은 저장하므로 정상이다. 그래서 `set -e`는 쓰지 않는다. `ctx-v1`을 처음 돌릴 때는 BM25 토큰 캐시를 새로 만드느라 몇 분 더 걸린다.

```bash
P=docs/experiments/ctx_exp_2x2
OUT=data/data_evaluation/retrieval_poc_runs/ctx_exp_2x2
IDX_V1=<ctx-v1 Dense 색인 폴더 이름>
IDX_V2=<ctx-v2-annex-heading Dense 색인 폴더 이름>
mkdir -p $OUT

run() {  # $1=조합 이름, $2=색인 버전
  uv run python -m scripts.verify_violation_labels --retriever fused --index-version "$2" --out $OUT/labels_$1.json
  uv run python -m scripts.verify_ad_copy_retrieval --retriever fused --index-version "$2" --out $OUT/adcopy_$1.json
}

git status --short src                       # 빈 출력이어야 한다

run ctx2_exp2 "$IDX_V2"                      # 1) 변경 후 그대로

git apply $P/expansion_v1.patch
run ctx2_exp1 "$IDX_V2"                      # 2) 색인 v2 + 확장 v1

git apply $P/ctx_v1.patch
run ctx1_exp1 "$IDX_V1"                      # 3) 색인 v1 + 확장 v1

git apply -R $P/expansion_v1.patch
run ctx1_exp2 "$IDX_V1"                      # 4) 색인 v1 + 확장 v2

git apply -R $P/ctx_v1.patch
git status --short src                       # 다시 빈 출력이어야 한다
```

각 조합이 실제로 적용됐는지는 결과 JSON으로 확인한다. `labels_*.json`의 `strategy`가 확장 버전이고, 각 사례의 `index_version`이 사용한 색인이다.

## 돌려받을 것

1. `data/data_evaluation/retrieval_poc_runs/ctx_exp_2x2/` 아래 JSON 8개
2. `IDX_V1`, `IDX_V2`의 **전체** 폴더 이름 (보고서에는 끝부분만 표시돼 `ctx-v1`과 `v2` 차이가 가려졌다)
3. `git rev-parse HEAD` 결과와 `sha256sum data/data_chunking/text_chunks.jsonl` 결과
4. 보고서의 "원문 질의 정답 청크 순위(후보 300건)" 표를 만든 도구가 위 두 스크립트와 다르다면, 그 도구로 네 조합을 똑같이 돌린 결과

## 결과를 읽을 때 주의할 점

- 확장 v2 규칙은 L08(무첨가)과 L09(최초·1위)를 보고 추가됐다. 따라서 이 두 표본에서 확장 v2가 이기는 것은 예상된 결과이고, 일반화 근거가 되지 않는다.
- 표본이 8~9건이라 1건 차이가 Hit 기준 11~12%p다. 순위 변화는 표본별로 보고, 퍼센트는 참고만 한다.
- 개별인정형 변경(`232afb7`, `5a87a68`)의 영향은 이 실험에서 분리하지 않는다. 네 조합 모두 그 변경이 들어간 코드로 돌리기 때문에, 보고서의 "변경 전" 수치와 조합 `ctx1_exp1`이 다르게 나오면 그 차이가 개별인정형 변경의 영향이다.

## 결과 (2026-12-02 실행, 「검색 성능 2×2 분리 실험 보고서」)

| 조합 | 라벨 Hit@5 | 라벨 Hit@1 | 라벨 MRR@5 | 광고 문구 MRR |
|---|---|---|---|---|
| 색인 v1 + 확장 v1 | 7/9 | 6/9 | 0.7222 | 0.9167 |
| 색인 v1 + 확장 v2 | 9/9 | 6/9 | 0.8333 | 0.9167 |
| 색인 v2 + 확장 v1 | 7/9 | 5/9 | 0.6389 | 0.7083 |
| 색인 v2 + 확장 v2 (main) | 9/9 | 5/9 | 0.7500 | 0.7083 |

- Hit@5 개선(L08·L09)은 확장 v2에서, 순위 하락(L01 1→2, L02 1→4, HONEY 1→2)은 색인 문맥 v2에서 나왔다. 두 요인의 상호작용은 보이지 않았다.
- 라벨 9건에는 같은 문구가 있고(L04=L05), 광고 문구 Q01~Q05는 라벨 L01~L07과 같은 문구다. 독립 문구는 HONEY를 빼면 8개다.
- main 적용 여부는 확장 규칙 설계에 쓰지 않은 표본과 Agent 최종 판정 비교 뒤에 정한다.

## 후속 도구

- `scripts/verify_violation_labels.py`: 코드 단위와 정답 별표 행 단위 순위, Hit@1·Hit@5·MRR@5, 같은 문구를 한 번만 센 지표, 재현 정보(git 커밋·미커밋 여부·전체 색인 ID·청크/라벨 해시)를 결과 JSON에 남긴다.
- `scripts/verify_ad_copy_retrieval.py`: 문항마다 라벨 세트와 같은 문구인지(`same_copy_as_labels`)와 재현 정보를 남긴다.
- `scripts/diagnose_annex_heading.py`: 같은 청크로 BM25 색인을 호 제목 없이/있이 두 벌 만들어 표본별 정답 순위와 정답 위로 올라온 청크(같은 호 형제 행 포함)를 비교한다. Dense·Fused는 GPU 색인이 필요해 포함하지 않는다.
- `scripts/diagnose_annex_heading_fused.py`: ctx-v1·ctx-v2 Dense 색인 폴더를 직접 불러와 어댑터와 같은 순서로 최종 상위 5건을 다시 계산하고, 정답 위로 올라온 청크의 질의별 BM25·Dense 순위를 남긴다. GPU 없이 CPU로 돈다(질의 임베딩만 계산).

## 원인 진단 (2026-12-02, `diagnose_annex_heading_fused.py`)

팀원 2×2 원자료(`labels_ctx{1,2}_exp2.json`)의 상위 5건을 L01~L10 8개 고유 문구 모두 그대로 재현한 뒤 나눠 봤다.

- **3호 표본(L01·HONEY 하락, L03 상위 5건 잠식):** 3호의 목 가~라(R013~R016)는 위반 유형이 아니라 **3호에서 제외되는 예외**다(3호 본문 끝: "다음 각 목의 어느 하나에 해당하는 표시ㆍ광고는 제외한다"). v2는 이 예외 행에도 3호 제목을 붙여, 예외 행이 BM25·Dense 모두에서 크게 올랐다(L01 R013: 기능성 확장 질의 BM25 32→4위, Dense 26→4위). 그 결과 v2 상위 5건 중 4건이 코드 없는 예외 행이고, 정답 R012는 Dense 3→5위로 밀렸다. 정답 코드 순위가 1→2위로만 내려가 지표 하락은 작지만, Agent가 받는 근거 5건이 "위반이 아닌 경우" 위주가 된다.
- **L02(5-나) 1→4위:** 정답 R025 자체의 순위는 v1·v2가 같다(원문·원재료 확장 질의 BM25 1위, Dense 1위). 1호·2호 목 행이 "질병 예방ㆍ치료", "의약품" 호 제목을 얻어 세 질의 모두에서 중간 순위에 오르고(R004: 원재료 확장 질의 BM25 19→5위, Dense 밖→33위), 질의 간 RRF에서 점수가 쌓여 정답을 앞질렀다. 같은 호 형제 행 문제는 아니다.
- **L08 원문 질의:** 깊이 100 안에서는 v1·v2 모두 정답 행이 없다. 최종 상위 5건(2위)은 확장 질의가 만들고 v1·v2가 같다. 보고서의 146·274위 → 300위 밖 변화는 최종 결과에 영향이 없었다.
- 앞서 BM25 단독 진단(`diagnose_annex_heading.py`)에서 "같은 호 형제 0건"으로 나온 것은 정답이 호 행(R012)일 때 같은 호를 못 묶던 버그 때문이었다. 고친 뒤에는 위 해석과 맞는다.
