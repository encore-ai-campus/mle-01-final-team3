# 보고서 근거 출처 정확도 증빙 (2026-12-17)

점검 결과와 원인·조치는 [report_source_accuracy_2026-12-17.md](report_source_accuracy_2026-12-17.md)에 있다.
이 문서는 그 결과를 뒷받침하는 화면 캡처와 대조 결과 파일을 모은 것이다.

증빙 파일 위치: `docs/experiments/evidence/report_source_accuracy_2026-12-17/`

## 증빙 1. 보고서 화면에 법령명·조항·원문이 보인다 (revw_074)

대상: "저당 에너지바" 1차 심의 보고서 (검토 ID revw_074, 실행 ID run_125, 2026-12-17 작성, 부적합)

### 1-1. 보고서 전체 화면

![보고서 화면](evidence/report_source_accuracy_2026-12-17/screenshots/01_report_screen_revw_074.png)

### 1-2. 근거 카드

![근거 카드](evidence/report_source_accuracy_2026-12-17/screenshots/02_evidence_card_revw_074.png)

화면에 보이는 근거 항목:

| 항목 | 화면 표시 |
|---|---|
| 법령명 | 식품 등의 표시ㆍ광고에 관한 법률 시행령 (법령 원문 링크) |
| 조항 (위치) | 별표 1 제4호 나목 |
| 원문 (내용) | 나. 건강기능식품의 경우 식품의약품안전처장이 인정하지 않은 기능성을 나타내는 내용의 표시ㆍ광고 |
| 시행일 | 2025-09-19 |
| 위반 유형 | 4-나 |

청크 ID는 사람이 읽을 수 없는 내부 번호라 화면에 일부러 표시하지 않는다. 청크 ID와 원문 대조 결과는 증빙 3의 대조표에 있다.

### 1-3. 법령 원문 PDF

![법령 원문 PDF](evidence/report_source_accuracy_2026-12-17/screenshots/03_law_pdf_annex1_4na.png)

법령명 링크로 연 시행령 [별표 1] 원문이다. "4. 거짓ㆍ과장된 다음 각 목의 표시 또는 광고" 아래 "나." 문장이 화면의 "내용"과 글자까지 같다.
위반 유형 4-나도 별표 1 제4호 나목과 맞는다.

### 1-4. 보고서 PDF 저장본

![보고서 PDF](evidence/report_source_accuracy_2026-12-17/screenshots/04_report_pdf_revw_074.png)

같은 보고서를 [PDF 저장]으로 받은 파일이다. 판정(부적합), 검토한 광고 문구, 판단 근거, 위반 유형(별표 1 4-나), 근거 법령명(식품 등의 표시ㆍ광고에 관한 법률 시행령)이 화면과 같게 들어 있다.
![보고서 PDF 근거 부분](evidence/report_source_accuracy_2026-12-17/screenshots/05_report_pdf_evidence_revw_074.png)

PDF의 근거 칸에도 화면과 같은 세 가지가 들어 있다.

| 항목 | PDF 표시 |
|---|---|
| 법령명 | 식품 등의 표시ㆍ광고에 관한 법률 시행령 |
| 조항 | 별표 1 제4호 나목 · 시행 2025-09-19 |
| 원문 | 나. 건강기능식품의 경우 식품의약품안전처장이 인정하지 않은 기능성을 나타내는 내용의 표시ㆍ광고 |

## 증빙 2. revw_074 근거 대조 결과

파일: `audit_revw_074/` (evidence.csv, mismatches.csv, summary.json)

| 근거 | 일치 | 불일치 |
|---|---|---|
| 1 | 1 | 0 |

| 항목 | 값 |
|---|---|
| 청크 ID | 426e03491e10c123:B001:R019 |
| 문서 ID | 426e03491e10c123 |
| 보고서 위치 | 별표 1 / 원본 줄 58-59 (화면은 청크 ID로 "별표 1 제4호 나목"을 만들어 보여 준다) |
| 청크 위치 | 별표 1 / 원본 줄 58-59 |
| 원문 대조 | 일치 |

화면, 저장된 근거, 청크 원문, 법령 PDF 네 곳이 서로 맞는다.

## 증빙 3. DB 보고서 전체 대조 결과 (2026-12-16)

파일: `audit_all_2026-12-16/` (evidence.csv 근거별 대조표, mismatches.csv 불일치 목록, summary.json 집계)

| 단위 | 일치 / 전체 | 정확도 |
|---|---|---|
| 근거 | 57 / 59 | 96.6% |
| 보고서 (근거가 있는 보고서) | 54 / 55 | 98.2% |

불일치 2건 (mismatches.csv):

| 보고서 | 청크 ID | 보고서 인용 | 실제 조항 |
|---|---|---|---|
| run_048 (revw_027) | c7db9cc3644c38da:A020:P001:I002:V002 | 제20조 제1항 제2호 | 제20조의3 |
| run_048 (revw_027) | c7db9cc3644c38da:A020:P001:I001:V002 | 제20조 제1항 제1호 | 제20조의3 |

원인은 청크 생성 때 '조의N'이 빠진 것이고, PR #207에서 고쳤다.

## 증빙 4. revw_027 재검토 결과 (2026-12-17)

파일: `audit_rerun_revw_027/` (rerun_report.json 재검토 보고서, summary.json 대조 집계)

- 운영 워커와 같은 과정으로 다시 검토했다. DB에는 쓰지 않았다.
- 판정은 이전과 같은 적합이고, 최종 근거는 0개라 대조할 근거가 없었다.
- 제20조의3 청크는 후보로 찾았고(rerun_report.json의 candidateAudit), 지금 청크의 조항 위치는 "제20조의3 제1호", "제20조의3 제2호"다.

## 파일 목록

```
docs/experiments/evidence/report_source_accuracy_2026-12-17/
├── screenshots/
│   ├── 01_report_screen_revw_074.png   보고서 전체 화면
│   ├── 02_evidence_card_revw_074.png   근거 카드
│   ├── 03_law_pdf_annex1_4na.png       시행령 별표 1 원문 PDF
│   ├── 04_report_pdf_revw_074.png      보고서 PDF 저장본 (윗부분)
│   └── 05_report_pdf_evidence_revw_074.png  보고서 PDF 저장본 (근거 부분)
├── audit_revw_074/                     revw_074 대조 (근거 1, 일치 1)
├── audit_all_2026-12-16/               DB 보고서 70개 대조 (근거 59, 일치 57)
└── audit_rerun_revw_027/               revw_027 재검토 보고서와 대조 집계
```
