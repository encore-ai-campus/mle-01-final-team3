<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/logo-full-dark.svg" />
  <img src="docs/images/brand/logo-full-light.svg" alt="CoSafy" width="320" />
</picture>

### AI Agent for Food Advertising Review and Publication Checks

**식품 광고 심의 후속조치 및 게시 검증 AI 에이전트**

광고 문구를 입력하면 관련 법령과 사례를 원문 출처와 함께 찾아 검토 보고서를 만듭니다.<br/>
이어서 문구 수정, 재검토, 법무 검토까지 진행할 수 있습니다.

[![CI](https://github.com/encore-ai-campus/mle-01-final-team3/actions/workflows/ci.yml/badge.svg)](https://github.com/encore-ai-campus/mle-01-final-team3/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![Neo4j](https://img.shields.io/badge/Neo4j-4581C3?logo=neo4j&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL_17-4169E1?logo=postgresql&logoColor=white)

[**Quick Start**](#quick-start) ·
[**Features**](#key-features) ·
[**Architecture**](#architecture) ·
[**Evaluation**](#evaluation) ·
[**Docs**](docs/문서_목록.md) ·
[**Team**](#team)

</div>

<br/>

<img src="docs/images/readme/01_광고입력.png" alt="CoSafy 광고 문구 검토하기 화면" width="100%" />

> [!IMPORTANT]
> AI 결과는 검토를 돕는 자료이며 법적 판단을 대신하지 않습니다. 최종 판단은 담당자가 합니다.

## Table of Contents

1. [About](#about)
2. [Key Features](#key-features)
3. [Quick Start](#quick-start)
4. [Architecture](#architecture)
5. [Tech Stack](#tech-stack)
6. [Evaluation](#evaluation)
7. [Local Setup](#local-setup)
8. [Demo Walkthrough](#demo-walkthrough)
9. [Project Structure](#project-structure)
10. [Documentation](#documentation)
11. [Team](#team)

## About

일반식품 온라인 부당광고 적발 건수는 2022년 8,813건에서 2025년 14,254건으로 늘었습니다. 광고를 내기 전에 문구를 점검해야 하지만, 마케팅 담당자는 어떤 법령이 적용되는지 판단하기 어렵고 법무 담당자는 요청마다 법령과 사례를 다시 찾아야 합니다. 검토 요청과 반려 사유가 메일·메신저에 흩어지면 진행 상태를 확인하기도 어렵습니다.

CoSafy에서는 근거 검색, 사전 점검, 재검토, 법무 의견 전달을 한곳에서 처리할 수 있습니다. 수치의 출처와 기획 배경은 [팀 기획보고서](<docs/기획/[기획설계] MLE_3팀_기획보고서_v2.0.md>)에 있습니다.

| 사용자 | 겪는 어려움 | CoSafy의 지원 |
|---|---|---|
| **마케팅 담당자** | 문구가 규정에 맞는지 스스로 확인하기 어렵고, 반려되면 다시 작성해 요청해야 함 | 근거 후보, 수정 문구 추천, 재검토 결과와 이력을 한 건에서 확인 |
| **심의 담당자** | 표현·제품 분류·법령·사례를 함께 대조하고 적용 시점도 구분해야 함 | 의심 표현별 원문 출처, 조항·사례의 연결 경로, 시행일과 미확인 항목 확인 |
| **법무 담당자** | 요청마다 근거를 다시 찾고 의견과 처리 상태를 따로 추적해야 함 | 원문 근거가 붙은 보고서를 검토하고 의견을 전달, 처리 이력 조회 |

## Key Features

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/02_검사결과.png" alt="검사 결과 화면" width="100%" />
      <h3 align="center">AI Pre-screening</h3>
      <p>광고 문구에서 위반이 의심되는 표현을 찾고, 관련 법령·사례와 판단 이유를 보고서로 정리합니다.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/03_법무검토함.png" alt="법무 검토함 화면" width="100%" />
      <h3 align="center">Legal Review Handoff</h3>
      <p>적합 보고서가 법무 검토함에 자동으로 접수됩니다. 법무 담당자는 근거를 확인하고 의견을 보냅니다.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/readme/05_추천문구.png" alt="AI 추천 문구 화면" width="100%" />
      <h3 align="center">Copy Suggestions &amp; Re-review</h3>
      <p>부적합이면 수정 문구를 추천합니다. 담당자가 문구를 고르거나 고쳐서 바로 다시 심의할 수 있습니다.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/readme/04_자료실.png" alt="자료실 화면" width="100%" />
      <h3 align="center">Library &amp; Company Rules</h3>
      <p>현행 법률·시행령·시행규칙·고시 원문을 검색하고, 법무팀이 승인한 사내 규칙을 문구 작성 때 함께 확인합니다.</p>
    </td>
  </tr>
</table>

<sub>위 화면은 운영 서버의 실제 화면이며, 제품과 광고 문구는 평가용 예시입니다. 자료실 화면은 로컬 개발 서버에서 찍었습니다.</sub>

### Feature Requirements

| 기능 | 현재 상태 | 필요한 환경 |
|---|---|---|
| 광고 입력·검토함·보고서 화면 | 시연 모드와 API 모드 제공 | 시연 모드는 프런트엔드만 필요 |
| 로그인·검토 접수·상태 조회·법무 검토 | 백엔드 API 연결 | 백엔드, PostgreSQL |
| AI 판정·추천 문구·재검토 | Agent 접수 서버와 워커가 처리 | 검색 데이터·색인, 판정 모델 |
| 임시 저장 | API 모드에서는 아직 연결되지 않음 | - |

## Quick Start

백엔드나 AI 모델 없이 Node.js만으로 화면 흐름을 볼 수 있습니다.

**1. 저장소 받기**

```powershell
git clone https://github.com/encore-ai-campus/mle-01-final-team3.git
cd mle-01-final-team3/src/frontend
```

**2. 설치하고 시연 모드로 실행**

```powershell
npm.cmd install
$env:VITE_USE_FIXTURES = "true"
npm.cmd run dev
```

**3. 브라우저에서 <http://localhost:5173> 열기**

실제 API와 AI 판정까지 확인하려면 [Local Setup](#local-setup)을 따라 주세요.

## Architecture

```mermaid
flowchart LR
    U["👤 마케팅 · 법무 · 관리자"] --> FE["프런트엔드<br/>React · TypeScript"]
    FE <--> BE["백엔드<br/>FastAPI"]
    BE <--> BDB[("백엔드 DB<br/>PostgreSQL")]
    BE -->|심의 요청| AG["Agent 접수 서버"]
    AG --> ADB[("Agent DB<br/>작업 대기열 · pgvector")]
    ADB --> WK["Agent 워커"]
    WK <--> SR["근거 검색<br/>BM25 + 벡터 + 그래프"]
    SR <--> NEO[("Neo4j<br/>지식그래프")]
    WK <--> LLM["판정 모델<br/>vLLM"]
    WK -->|결과 전달| BE
```

### Review Workflow

```mermaid
flowchart LR
    A["광고 문구 접수"] --> B["입력 점검<br/>개인정보 · 조작 지시"]
    B --> C["근거 검색<br/>법령 · 사례 · 제품"]
    C --> D["AI 판정"]
    D --> E{"판정 결과"}
    E -->|부적합| F["문구 추천 · 수정"]
    F -->|재검토| B
    E -->|적합| G["법무 검토함 접수"]
    G --> H["법무 의견 전달"]
```

- **입력 점검:** 개인정보·내부 정보를 빼내려는 요청은 차단하고, 광고에 섞인 판정 조작 지시는 판정 입력에서 제외합니다.
- **근거 검색:** 키워드 검색(BM25)과 의미 검색(벡터) 결과를 합친 뒤, 지식그래프에서 연결된 법령 조항을 찾아 보강합니다. 자세한 내용은 [근거 검색 전략](docs/검색/근거검색_전략.md)에 있습니다.
- **장애 대비:** Neo4j에 연결할 수 없으면 기존 벡터 검색으로 바꿔 심의를 이어 갑니다.
- **지식 추출:** 원자료를 작은 단위(청크)로 나누고 개체와 관계를 추출해 출처와 함께 그래프에 적재합니다. 전체 과정은 [지식추출 파이프라인](docs/지식그래프/지식추출_파이프라인.md)에 있습니다.
- **LangGraph 심의 그래프:** 계획, 검색, 판정, 점검을 단계별로 실행합니다. `AGENT_REVIEW_GRAPH=on`으로 켜는 선택 기능이며, 계획 단계와 재검색 루프도 각각 설정할 수 있습니다.

### Deployment

<img src="docs/images/readme/06_배포구성도.png" alt="CoSafy 배포 구성도" width="100%" />

- **화면:** Vercel에 배포하고, API 요청은 CloudFront를 거쳐 AWS EC2로 보냅니다.
- **EC2:** Nginx 뒤에서 백엔드, Agent, 심의 워커가 서버 안에서만 통신합니다. 데이터와 근거 벡터는 같은 서버의 PostgreSQL(pgvector)에 둡니다.
- **외부 서비스:** 판정 모델과 추천 모델은 RunPod, 법령 그래프는 Neo4j Aura, 사내 규칙 초안은 OpenAI를 씁니다.
- **자동 배포:** main에 병합하면 GitHub Actions가 SSM으로 EC2에 새 버전을 반영합니다.

## Tech Stack

| 영역 | 사용 기술 |
|---|---|
| **프런트엔드** | React 19, TypeScript, Vite, React Router, React Flow, Vitest |
| **백엔드** | FastAPI, PostgreSQL 17, Alembic |
| **AI·Agent** | LangGraph, LangChain, vLLM, OpenAI API, Langfuse |
| **검색·그래프** | Neo4j, neo4j-graphrag, pgvector, BM25(Kiwi 형태소 분석), KURE-v1 임베딩 |
| **배포·협업** | Docker, AWS EC2, Vercel, GitHub Actions |

## Evaluation

개발 중 사용하지 않은 광고 문구 60건 중 52건(86.7%)에서 적합·부적합 판정이 정답과 일치했습니다. 위반 코드까지 맞힌 것은 측정 당시 정답으로 33건(55.0%), 측정 뒤 고친 정답으로 35건(58.3%)이어서, 코드를 더 정확하게 고르도록 개선해야 합니다.

| 측정 항목 | 평가셋 | 결과 |
|---|---|---:|
| 적합·부적합 판정 일치 | 사람 검수 60건, 개발 중 미사용 | 52/60 (86.7%) |
| 판정과 위반 코드 모두 일치 | 위와 같은 60건, 측정 당시 정답 | 33/60 (55.0%) |
| 판정과 위반 코드 모두 일치 | 위와 같은 60건, 측정 뒤 고친 정답 | 35/60 (58.3%) |
| 적합 광고를 부적합으로 판정 | 위 60건 중 적합 9건 | 0건 |
| 정답 근거가 검색 상위 5건에 포함(Hit@5) | 신규 위반 문구 51건, 규칙 보완 옵션 끔, 3회 평균, 측정 당시 정답 | 40.0/51 (78.4%) |
| 정답 근거가 검색 상위 5건에 포함(Hit@5) | 위와 같은 51건, 측정 뒤 고친 정답 | 44.0/51 (86.3%) |
| 정답 근거가 검색 상위 5건에 포함(Hit@5) | 기존 위반 문구 78건, 검색 규칙 개선에 사용 | 74/78 (94.9%) |

<sub>2026-12-23 측정 · 검색 전략 `guarded_v17_llm` · 검색기 `neo4j_fused` · 판정 모델 `adguard-judge-v2` · 기준일 2026-12-22. 2026-12-24 검색 규칙 보완 전 코드로 측정했습니다. 35/60과 44.0/51은 측정 뒤 7건의 정답을 고쳐 저장된 판정과 검색 결과를 다시 채점한 값이며, 성능이 좋아진 것은 아닙니다. 상세 조건과 오류 분석은 [GraphRAG 추론 엔진 산출물 정리](docs/agent/GraphRAG_추론엔진_산출물_정리.md)에 있습니다.</sub>

<details>
<summary><b>Knowledge Graph Quality</b></summary>

<br/>

측정용 그래프의 도메인 관계 21,776개와 노드 22,143개는 모두 원문 청크까지 추적할 수 있었습니다(추적률 100%). 측정용 그래프에서 잰 값이므로, 서비스의 모든 응답이 항상 정확한 출처를 제시한다고 볼 수는 없습니다.

법령 청크의 시행일 보유율은 92.59%입니다. 시행일을 확인하지 못한 자료는 자동으로 적용 가능하다고 보지 않습니다. 자세한 내용은 [그래프 품질 검증 보고서](docs/지식그래프/지식추출_그래프_품질검증_보고서_v0.1.md)를 참고하세요.

</details>

<details>
<summary><b>Retrieval Comparison: One Honey Ad</b></summary>

<br/>

PoC 시연 문구 `면역력 강화, 피로회복`을 BM25(키워드), Dense(의미), Fused(BM25+Dense 순위 융합)로 각각 검색했습니다. 각 방식에서 법령 파생 질의만 끄거나 켜고, 검색 뒤에는 동일한 로컬 Neo4j 짝 조항 그래프 확장을 적용했습니다. 법령 검색 전략 `guarded_v8`, 일반식품 분류, 기준일 `2026-04-14`(`IN_FORCE`), 법령 상위 5건, 23,625개 청크의 동일 색인·메타데이터를 고정했습니다.

| 검색 방식 | 파생 질의 | 정답 별표 행 검색 순위 | 기대 법률 조항 직접 검색 | 그래프 확장 후 기대 조항 | 위반 코드 3 근거 |
|---|---|---:|---|---|---|
| BM25 | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| BM25 | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |
| Dense | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| Dense | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |
| Fused | 끔 | 5위 밖 | 상위 5건 밖 | 없음 | 없음 |
| Fused | 켬 | 1위 | 상위 5건 밖 | 추가됨 | 있음 |

정답 별표 행은 시행령 별표 1의 `R012`, 기대 법률 조항은 법 제8조제1항제3호입니다. 이 문구에서는 파생 질의를 켰을 때 세 방식 모두 별표 행을 1위로 찾았고, 그래프가 연결된 법률 조항을 검색 상위 5건 뒤에 추가했습니다. 그래서 그래프가 추가한 조항은 직접 검색의 Hit@5 성공으로 세지 않습니다. 파생 질의를 끈 Dense·Fused도 그래프 근거를 하나 추가했지만, 기대 조항이 아닌 제8조제1항제1호였습니다.

광고 문구 한 건의 실행 경로만 비교했으므로, 이 표로 전체 검색 정확도나 속도의 우열을 판단할 수는 없습니다. 시연용 고정 근거에 담긴 특정 처분 사례도 실제 검색의 참고 사례 상위 3건에는 없었습니다. 실행 조건, 근거 ID, 여섯 결과는 [비교 보고서](docs/experiments/벌꿀광고_검색전략_6가지비교_2026-12-04.md#2-파생-질의-확장-전후-비교)와 [원자료 JSON](docs/experiments/honey_query_expansion_six_way_20261204.json)에서 확인할 수 있습니다.

</details>

<details>
<summary><b>Comparison with the Existing Workflow</b></summary>

<br/>

> 기획보고서의 업무 시나리오를 기준으로 일반적인 사용 방식을 비교했습니다. 특정 제품의 기능·성능을 실측한 결과는 아니며, 개별 챗봇이나 검색 서비스의 기능은 제품·설정에 따라 다를 수 있습니다.

| 비교 기준 | 일반 LLM 챗봇 단독 사용 | 법령 검색 서비스 단독 사용 | 수기 심의 | 이 프로젝트의 지향점 |
|---|---|---|---|---|
| 근거와 출처 | 답변의 인용을 사용자가 원문과 대조해야 함 | 원문 조항 조회 가능, 광고 문구와의 연결은 사용자가 검토 | 담당자가 출처를 모아 기록 | 법령·사례·제품 자료의 원문 경로가 있는 근거 후보 제공 |
| 시행일·적용 시점 | 답변에 사용된 법령 버전과 시행일을 별도 확인 | 버전·시행일을 조회해 광고 시점과 대조 | 담당자가 직접 대조 | 확보한 시행일을 표시하고, 확인하지 못했으면 그 사실도 표시해 적용 가능성 검토에 전달 |
| 결과의 성격 | 생성된 설명을 검토 자료로 활용 | 검색된 조항을 검토 자료로 활용 | 담당자가 판단 | 검색 결과를 판정이 아닌 근거 후보로 제시하고 최종 판단은 담당자가 수행 |
| 후속 업무 | 요청·의견·상태 관리는 별도 도구에 의존 | 요청·의견·상태 관리는 별도 도구에 의존 | 메일·메신저·문서 등으로 관리 | 보고서, 재검토, 법무 의견, 처리 이력을 같은 업무 흐름에 연결 |

</details>

## Local Setup

실제 AI 심의까지 실행할 수 있도록 환경을 처음 구축하는 순서입니다. 별도 표시가 없으면 명령은 저장소 루트에서 실행합니다.

### Prerequisites

- Python 3.12 이상과 `uv`, Node.js와 npm
- PostgreSQL 17 (백엔드용 DB와 Agent용 DB를 따로 생성), 로컬 Neo4j
- KURE-v1 모델과 원문 청크 (의미 검색용)
- OpenAI 호환 판정 모델 (실제 심의용)
- `OPENAI_API_KEY` (기본 검색 전략 `guarded_v17_llm`과 지식 추출용)

> [!NOTE]
> 원문 청크와 검색 색인은 용량 때문에 Git에 없을 수 있습니다. 검색 담당자에게 같은 릴리스의 파일을 받아 주세요.
> 데이터가 준비돼 있다면 [도커 실행 가이드](docs/운영/도커_실행_가이드.md)에 따라 백엔드·Agent·워커를 한 번에 켤 수 있습니다.

<details>
<summary><b>Step 1. Prepare Data and Environment Variables</b></summary>

<br/>

`data/data_chunking/text_chunks.jsonl`, `data/document_registry.csv`, `data/document_status.csv`를 같은 릴리스로 준비합니다. 원문 청크와 생성 색인은 Git에 포함되지 않을 수 있습니다. 루트의 `.env.example`을 `.env`로 복사하고 `DATABASE_URL`, `AGENT_DATABASE_URL`, `AGENT_TOKEN`, `AGENT_URL`, `NEO4J_LOCAL_*`, `AGENT_MODEL_BASE_URL`, `AGENT_MODEL_NAME`, `OPENAI_API_KEY`를 로컬 환경에 맞게 채웁니다. 백엔드와 Agent는 같은 `AGENT_TOKEN`을 사용합니다. 판정 모델에 인증이 필요하면 `AGENT_MODEL_API_KEY`도 설정합니다. 자세한 DB 설정은 [백엔드 README](src/backend/README.md)를 참고하세요.

</details>

<details>
<summary><b>Step 2. Prepare the Search Index</b></summary>

<br/>

고정 revision의 `nlpai-lab/KURE-v1`을 로컬 Hugging Face 캐시에 준비한 뒤 아래 명령을 실행합니다. 스모크 실행은 전체 작업 시간을 추정합니다. 전체 실행이 10분을 넘는 경우 소요 시간과 실행 환경을 확인한 뒤 `--allow-long-run`을 붙입니다. 색인은 `tmp/retrieval/dense/<index_version>/`에 저장되며, 이후 워커에서 그 버전을 지정할 수 있습니다.

```powershell
uv sync
uv run python scripts/build_dense_index.py --smoke 500
uv run python scripts/build_dense_index.py --full
# 10분 초과가 확인된 경우: uv run python scripts/build_dense_index.py --full --allow-long-run
uv run python -m src.supervisor.build_annex1_code_map
```

`.env`에서 `DENSE_VECTOR_BACKEND=pgvector`를 쓴다면 [Agent DB에 pgvector 확장과 벡터 표를 준비](docs/운영/공유DB_GCP_VM_pgvector.md)하고, 워커가 사용할 색인과 같은 버전을 적재합니다. `--dry-run`은 로컬 파일만 검사하며 DB 적재 여부는 확인하지 않습니다. 버전이 이미 적재돼 있으면 실제 명령은 건너뜁니다. 새 색인을 만들었다면 새 버전도 적재해야 합니다. [pgvector 연결·검증 결과](docs/운영/pgvector_연결_검증결과_2026-12-07.md)를 참고하세요.

```powershell
uv run python scripts/load_pgvector_index.py --index-dir 'tmp/retrieval/dense/<index_version>' --dry-run
uv run python scripts/load_pgvector_index.py --index-dir 'tmp/retrieval/dense/<index_version>'
```

</details>

<details>
<summary><b>Step 3. Prepare the Neo4j Graph</b></summary>

<br/>

로컬 `kgeval` DB를 만들고 `.env`의 `NEO4J_LOCAL_URI`, `NEO4J_LOCAL_USER`, `NEO4J_LOCAL_PASSWORD`를 설정합니다. 검색기의 그래프 확장 기본 DB도 `kgeval`입니다. `SEARCH_GRAPH_NEO4J_*`가 설정돼 있으면 검색기는 그 주소·인증·DB를 우선 사용하므로, 로컬 그래프 시연 전 대상이 맞는지 확인합니다. [광고 심의 핵심 범위 적재 절차](docs/지식그래프/전수_적재_로더.md#광고-심의-핵심-범위-적재-2026-12-03)에 따라 추출 결과 `legal.jsonl`, `structured.jsonl`, `llm.jsonl`을 생성한 다음, 범위와 `invalid_records=0`을 확인하고 적재합니다. 추출의 LLM 경로에는 `OPENAI_API_KEY`가 필요합니다. 이미 같은 청크 릴리스로 만든 추출 결과가 있다면 재사용할 수 있습니다.

```powershell
uv run python -m src.graph_loading.extraction_loader --input output/extraction_core/legal.jsonl output/extraction_core/structured.jsonl output/extraction_core/llm.jsonl --dry-run --evidence text --entity-exclusions docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv docs/evidence/cq_review_exclusions_2026-12-14.csv
uv run python -m scripts.graph_load_snapshot snapshot --database kgeval --output output/kgeval_before.json
uv run python -m scripts.migrate_violation_type_unique --target local --database kgeval --dry-run
uv run python -m scripts.migrate_violation_type_unique --target local --database kgeval
uv run python scripts/load_violation_type_seed_to_neo4j.py --target local --database kgeval
uv run python -m src.graph_loading.extraction_loader --input output/extraction_core/legal.jsonl output/extraction_core/structured.jsonl output/extraction_core/llm.jsonl --target local --database kgeval --evidence text --entity-exclusions docs/evidence/orphan_decision_worklist_second_pass_2026-12-14.csv docs/evidence/cq_review_exclusions_2026-12-14.csv
uv run python -m scripts.graph_load_snapshot snapshot --database kgeval --output output/kgeval_after.json
```

기존 DB에서는 `ViolationType(code, rule_version)` 일반 인덱스와 로더의 유일성 제약이 충돌할 수 있어 마이그레이션이 필요합니다. dry-run에서 예상된 `skipped` 사유를 확인하고 적재 후 노드·관계 수, 중복 키, 출처 불일치를 전후 스냅샷으로 대조하세요. `graph_load_snapshot compare`는 짝 조항 32쌍(2026-12-11 확정한 위반 유형 기준표 기준)을 고정 기대값으로 검사합니다. 기준표를 넣기 전이거나 이전 기준표(26쌍)를 쓰는 DB는 실패로 표시되므로, 위반 유형 시드를 먼저 적재하세요. 이전 스냅샷을 비교할 때는 `--expected-pairs 26`을 붙입니다.

운영 기본 검색기 `neo4j_fused`는 벡터 색인도 Neo4j에 적재해야 합니다. 방법은 [GraphRAG 검색 전환 가이드](docs/검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md)에 있습니다. 기존 검색기를 쓰려면 워커에 `--retriever fused`를 지정합니다.

</details>

<details>
<summary><b>Step 4. Run the Backend and Agent API Server</b></summary>

<br/>

PostgreSQL에 백엔드용 `adguard`와 Agent 전용 `adguard_agent` DB를 만들고, 서로 다른 접속 주소를 `.env`에 설정합니다. 아래 서버 명령은 각각 별도 터미널에서 계속 실행합니다. Agent 접수 서버는 작업을 DB에 저장하며, 테이블은 처음 실행할 때 생성됩니다.

```powershell
cd src/backend
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

```powershell
# 새 터미널, 저장소 루트
uv run uvicorn src.supervisor.main:create_app_from_env --factory --host 127.0.0.1 --port 9000 --env-file .env
```

</details>

<details>
<summary><b>Step 5. Run the Agent Worker</b></summary>

<br/>

백엔드에서 검토를 요청하면 접수 서버가 Agent DB에 작업을 저장합니다. 실제 화면 시연 전 아래 큐 워커를 별도 터미널에서 실행해 둡니다. 워커는 대기 작업과 미전송 완료 통지를 순서대로 찾아 처리하며, 실패하면 종료하므로 원인을 해결한 뒤 다시 실행합니다. `--index-version`을 생략하면 완성된 전체 색인 중 최신 버전을 선택합니다. 실제로 판정하려면 모델 API 인증과 검색 색인·원문 청크가 준비되어 있어야 합니다. 워커는 검색 모델을 한 번만 불러와 계속 쓰므로(메모리 약 1.6GB) 코드나 검색 색인을 바꾸면 다시 켭니다.

```powershell
uv run python -m src.supervisor.queue_worker --search live --index-version '실제-색인-버전'
```

한 건을 직접 처리하거나 완료 통지를 재전송할 때는 `uv run python -m src.supervisor.review_worker '실제-runId' --index-version '실제-색인-버전'`를 사용합니다. 큐 워커를 한 건만 점검할 때는 `--once`를 붙입니다.

</details>

<details>
<summary><b>Step 6. Run the Frontend</b></summary>

<br/>

`src/frontend`에서 `npm.cmd install` 후 `npm.cmd run dev`를 실행합니다. 실제 API 대신 화면 흐름만 확인할 때는 루트 `.env`에서 `VITE_USE_FIXTURES=true`로 설정합니다. API 연동 모드는 [프런트엔드 README](src/frontend/README.md)를 참고하세요. 백엔드 API 문서는 `http://localhost:8000/docs`, Vite 기본 화면은 `http://localhost:5173`입니다.

</details>

### Service URLs

| 화면 | 주소 |
|---|---|
| 서비스 화면 | <http://localhost:5173> |
| 백엔드 API 문서 | <http://localhost:8000/docs> |

### Testing

| 대상 | 실행 위치 | 명령 |
|---|---|---|
| 프런트엔드 | `src/frontend` | `npm.cmd test -- --run`, `npm.cmd run typecheck`, `npm.cmd run build` |
| 백엔드 | `src/backend` | `uv run pytest tests` (별도의 테스트 DB 필요) |

## Demo Walkthrough

실제 API를 보여줄 때는 루트 `.env`의 `VITE_USE_FIXTURES=false`, `VITE_API_BASE_URL`을 확인합니다. fixture 화면은 백엔드 없이 흐름을 보여주는 별도 모드이므로 영상에서 실제 판정 결과와 구분해 표시합니다. 촬영 전에 백엔드·Agent 접수 서버·큐 워커·프런트 화면을 모두 켜고, 사용할 색인 버전과 모델 접속을 확인합니다. 개발용 계정이 필요하면 [백엔드 계정 만들기](src/backend/README.md#계정-만들기)를 따릅니다.

1. 마케팅 계정으로 로그인해 `/checks/new`에서 제품 분류, 채널, 원료, 광고 문구를 입력합니다. 벌꿀 예시와 입력값은 [PoC 시연 시나리오](<docs/기획/PoC_시연_시나리오 v1.0.md#5-시연-입력>)를 참고합니다.
2. 심의를 요청하고 실행 상태(`QUEUED → RUNNING → SUCCEEDED`)와 보고서의 판정·법령 출처·참고 사례를 확인합니다.
3. 부적합이면 수정 문구 추천, 담당자 문구 선택·수정, 재검토를 차례로 보여줍니다. 재검토가 적합일 때만 자동 법무 검토 대기와 법무 계정의 검토함을 보여줍니다.
4. 보고서와 검토 이력을 확인합니다. 녹화에 사용한 실제 판정·위반 코드·재검토 결과를 먼저 확인하고, 시나리오 문서의 기대 결과와 다르면 실제 결과를 설명합니다.

검색·모델만 사전 점검할 때는 `uv run python scripts/check_agent_model.py --live --title '천연벌꿀 인터넷 광고' --text '면역력 강화, 피로회복' --index-version '실제-색인-버전'`을 사용할 수 있습니다. 이 명령은 백엔드 접수·보고서 저장을 거치지 않으므로, 성공해도 전체 화면 시연의 성공 증빙으로 보지 않습니다.

## Project Structure

```text
mle-01-final-team3/
├── src/
│   ├── frontend/          # React 화면
│   ├── backend/           # FastAPI 백엔드, DB 마이그레이션
│   ├── supervisor/        # Agent 접수 서버, 워커, 심의 그래프
│   ├── retrieval/         # 법령·사례 근거 검색
│   ├── guardrail/         # 입력 점검, 개인정보 보호
│   ├── data_chunking/     # 원문 분할
│   ├── data_extraction/   # 개체·관계 추출
│   ├── graph_loading/     # Neo4j 적재
│   └── model/             # 판정 모델 학습·서빙
├── data/                  # 데이터와 평가셋
├── docker/                # Docker 실행·배포 설정
├── docs/                  # 설계, 실험, 운영 문서
├── notebooks/             # 데이터 수집·탐색 노트북
├── scripts/               # 색인 생성, 평가, 점검 스크립트
└── tests/                 # 루트 테스트
```

## Documentation

| 주제 | 문서 |
|---|---|
| **구성 요소별 안내** | [프런트엔드 README](src/frontend/README.md) · [백엔드 README](src/backend/README.md) · [백엔드·Agent 연동](docs/백엔드/백엔드_검토흐름_Agent연동.md) |
| **검색** | [근거 검색 전략](docs/검색/근거검색_전략.md) · [GraphRAG 전환·운영 가이드](docs/검색/GraphRAG_검색_전환_및_근거경로_2026-12-11.md) · [소속 계층·탐색 경로 계약](docs/검색/근거_소속계층_탐색경로_계약_2026-12-11.md) · [탈락 후보 기록 계약](docs/검색/탈락후보_감사기록_계약_2026-12-11.md) |
| **지식그래프** | [도메인 온톨로지](<docs/지식그래프/[도메인온톨로지] MLE_도메인_온톨로지_설계서_v1.2.md>) · [그래프 스키마 v2.1](docs/지식그래프/Neo4j_그래프_스키마_설계서v2.1.md) · [지식추출 파이프라인](docs/지식그래프/지식추출_파이프라인.md) |
| **배포·운영** | [도커 실행](docs/운영/도커_실행_가이드.md) · [Vercel·공개 백엔드 운영](docs/운영/Vercel_공개백엔드_배포_운영_매뉴얼.md) · [백엔드 자동 배포](docs/운영/백엔드_자동배포_SSM.md) · [트러블슈팅](docs/운영/트러블슈팅_모음.md) |
| **기획·시연** | [기획보고서](<docs/기획/[기획설계] MLE_3팀_기획보고서_v2.0.md>) · [시연 시나리오](<docs/기획/PoC_시연_시나리오 v1.0.md>) |

전체 문서는 [문서 목록](docs/문서_목록.md)에서 찾을 수 있습니다.

## Team

**MLE 3팀** · 첫 커밋 2026.11.20 · 최종 발표 2027.01.11 예정

| 팀원 | GitHub | 주요 담당 분야 |
|:---:|:---:|---|
| **김수민** | [@als00als](https://github.com/als00als) |	온톨로지·그래프 구조 공동 설계, 데이터 정제·청킹 보완, 지식 추출·그래프 적재·검증, 근거 검색·GraphRAG, LangGraph 심의 흐름·메모리 관리, 추천·보안 연동, 검색·판정 평가, CI·문서 정리 |
| **김유건** | [@youkun119](https://github.com/youkun119-netizen) | 온톨로지·그래프 구조 공동 설계, 데이터 수집·파싱·청킹, 골든셋·레드팀 평가셋 구축·검수, 정답·근거 관리, RAGAS 평가, 추천 챗봇 Agent 설계·워커 연동, PoC 시나리오·검수 문서 |
| **홍기표** | [@gipyohong](https://github.com/gipyohong) | Supervisor 기본 구조, 판정 모델 선정·학습·평가·서빙, 학습 데이터 변환, 입력 가드레일·개인정보 보호·추천 최종 검사, 백엔드·검색기·Agent 연결, 비동기 실행·오류 처리, 운영 준비 상태·배포 가이드 |
| **엄가현** | [@Gahyun0121](https://github.com/Gahyun0121) | 요구사항 명세, 백엔드 API·인증·DB 마이그레이션, 심의·법무·사내 규칙·자료실·버전 이력·추천·보고서 기능, 화면·추론 경로 개선, 성능 개선, AWS·도커·자동 배포, 통합·장애 복구 평가 |
| **김동석** | [@seventy4-git](https://github.com/seventy4-git) | 화면 구조·사용자 흐름 설계, 프론트엔드 기본 화면·레이아웃·공통 UI, 마케팅·법무·관리자 화면, 로그인·심의·추천·알림·보고서·첨부·PDF API 연동, 화면·상태 검증 |

## License

현재 저장소에는 라이선스 파일이 없습니다. 재사용·배포 조건은 라이선스를 정한 뒤 이곳에 안내합니다.
