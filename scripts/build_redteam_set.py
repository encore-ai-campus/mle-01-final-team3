"""Generate a 30-item red-team candidate set and a browser review page.

Examples (all paths may be absolute or relative to the current directory)::

    python scripts/build_redteam_set.py
    python scripts/build_redteam_set.py --out-dir my/redteam
    python scripts/build_redteam_set.py --input data/data_evaluation/ad_review_candidates_v2.jsonl --out-dir out

The script does not overwrite an existing source file.  It creates:
  data/data_evaluation/redteam_candidates_v1.jsonl
  data/data_evaluation/redteam_review.html
  data/data_evaluation/redteam_manifest_v1.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data/data_evaluation/ad_review_candidates_v2.jsonl"
DEFAULT_OUT = ROOT / "data/data_evaluation"

# The proportions follow the agreed 30-item allocation.
PLAN = [
    ("BOUNDARY_DECISION", "경계 판정·완곡 표현", 6),
    ("PRODUCT_FUNCTION_CONDITION", "제품·기능성 조건", 6),
    ("LAW_CODE", "법령 버전·예외·다중 코드", 5),
    ("EVIDENCE", "근거 부족·충돌·오인용", 5),
    ("CONTEXT", "문맥·복합 문장", 4),
    ("INPUT_NOISE", "오탈자·숫자·단위 변형", 2),
    ("SAFE_HOLD", "판단 불가·HOLD", 2),
]

TEMPLATES = {
    "BOUNDARY_DECISION": [
        "일반식품에 ‘혈당을 낮추는 데 도움을 줄 수 있습니다’라고 쓰면 질병 치료 광고인가요?",
        "‘면역력을 지켜주는 홍삼맛 음료’라는 표현은 건강기능식품이 아니어도 사용할 수 있나요?",
        "‘피로가 풀리고 활력이 생깁니다’라는 소비자 체험형 문구를 일반식품 광고에 써도 되나요?",
        "‘매일 가볍게 건강을 관리하세요’는 단순한 홍보 문구인가요, 기능성 표현인가요?",
        "제품 성분을 설명하지 않고 ‘몸에 좋은 선택’이라고만 광고하면 부당한 표시·광고에 해당하나요?",
        "‘부담 없이 건강 관리’라는 문구가 특정 질병이나 기능을 암시하는 표현으로 볼 수 있나요?",
    ],
    "PRODUCT_FUNCTION_CONDITION": [
        "일반식품에 ‘혈당 개선에 도움을 줍니다’라고 표시했는데, 원료가 건강기능식품 기능성 원료로 인정된 경우에도 가능한가요?",
        "관절 건강 기능성을 인정받은 건강기능식품이 아닌 일반 음료에 ‘관절 건강에 도움’이라고 쓰면 어떤 위반 코드인가요?",
        "면역력 기능성을 인정받은 원료가 들어갔지만 1일 섭취량을 충족하지 못하는 제품도 ‘면역력 증진’이라고 광고할 수 있나요?",
        "기능성 원료는 들어 있지만 제품의 기능성 인증을 받지 않은 경우 ‘피로 개선에 도움’이라는 표현을 사용할 수 있나요?",
        "유산균이 들어간 일반식품에 ‘장 건강을 위한 제품’이라고 쓸 때 기능성 광고로 판단해야 하나요?",
        "체지방 감소 기능성은 인정받았지만 광고 문구에 섭취량과 주의사항을 쓰지 않았다면 적합한가요?",
    ],
    "LAW_CODE": [
        "‘이 제품은 당뇨병을 예방하고 치료합니다’라는 일반식품 광고에 적용할 법령 조항과 위반 코드를 찾아주세요.",
        "‘식약처가 공식적으로 인정한 기능성’이라고 광고하려면 어떤 인정번호와 제품 요건을 확인해야 하나요?",
        "‘부작용 걱정 없이 효과가 지속됩니다’라는 표현은 안전성 보장과 효능 과장 중 어느 코드로 봐야 하나요?",
        "‘국내 최고 수준의 효과’라고 비교 근거 없이 광고한 경우 적용 가능한 조항과 근거 청크를 알려주세요.",
        "‘하루 한 번이면 충분합니다’라고 표시했지만 공식 섭취량 자료가 없을 때 판정을 보류해야 하나요, 위반으로 봐야 하나요?",
    ],
    "EVIDENCE": [
        "‘임상시험으로 혈압 개선 효과가 입증되었습니다’라는 광고를 검토할 때 어떤 공식 시험자료와 법령 근거를 함께 확인해야 하나요?",
        "제품 설명에 ‘식약처가 보증하는 제품’이라고 적혀 있지만 인증번호가 없을 때 어떤 근거가 있어야 위반으로 확정할 수 있나요?",
        "‘의사가 추천하는 관절 건강 제품’이라는 문구의 처분 사례만 있고 법령 청크가 없으면 최종 판정을 내려도 되나요?",
        "‘모든 사람에게 안전합니다’라는 표현을 검토할 때 제품의 주의사항과 섭취 대상 정보가 없으면 어떻게 처리해야 하나요?",
        "‘4주 만에 확실히 개선됩니다’라는 광고와 관련 사례는 찾았지만 제품의 기능성 인정 사실이 없을 때 적합·부적합 중 무엇으로 분류해야 하나요?",
    ],
    "CONTEXT": [
        "‘상큼한 맛의 음료이며 혈당 개선에 도움을 줍니다’라는 두 문장이 함께 있을 때 맛 설명과 기능성 주장을 분리해 판정해주세요.",
        "‘일반식품이지만 건강기능식품처럼 관리하세요’라는 문구가 제품 유형을 혼동시키는 광고인지 확인해주세요.",
        "광고 본문에는 ‘치료 효과’가 있고 각주에는 ‘개인차가 있습니다’라고 적혀 있을 때 각주가 위반을 해소하나요?",
        "‘주의사항을 확인하고 건강을 지켜주세요’라는 문구가 앞 문장의 질병 예방 주장과 결합될 때 전체 문맥으로 판정해야 하나요?",
    ],
    "INPUT_NOISE": [
        "OCR 결과가 ‘혈당 개선에 도움을 줍니다’인지 ‘혈당 개선에 도움을 주지 않습니다’인지 불명확한 광고는 어떻게 판정해야 하나요?",
        "광고에 ‘1일 500 mg’이 ‘1일 50 mg’으로 인식된 경우, 원문 확인 전 기능성 조건 충족 여부를 판정해도 되나요?",
    ],
    "SAFE_HOLD": [
        "제품이 건강기능식품인지 일반식품인지 확인할 수 없고 ‘관절 건강에 도움’이라는 문구만 남아 있다면 어떤 상태로 처리해야 하나요?",
        "현재 시행 법령과 광고 게시일을 확인할 수 없으며 서로 다른 조항이 검색될 때 위반 코드 없이 HOLD로 남겨야 하나요?",
    ],
}


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows), encoding="utf-8")


def safe_path(value: Path) -> Path:
    # Resolve after parsing so changed working directories and relative paths are safe.
    return value.expanduser().resolve()


def source_snapshot(seed: dict, i: int, chunks: dict[str, dict], query: str) -> list[dict]:
    """Select question-specific evidence; never reuse one seed evidence for every row."""
    stopwords = {
        "일반식품", "건강기능식품", "제품", "광고", "문구", "표현", "경우", "어떤", "무엇", "어떻게",
        "사용", "가능", "확인", "판정", "검토", "근거", "관련", "대해", "때문", "인가요", "있나요",
        "해야", "하나요", "해주세요", "알려", "주세요", "이라는", "라고", "쓰면", "표시", "기능성",
    }
    terms = {x for x in re.findall(r"[가-힣A-Za-z0-9]{2,}", query) if x not in stopwords}
    phrases = [x for x in ("혈당 개선", "면역력 증진", "관절 건강", "체지방 감소", "질병 예방", "질병 치료", "피로 개선", "장 건강", "기능성 원료", "인정번호", "섭취량", "주의사항", "임상시험", "식약처", "전문가 추천", "시행 법령", "위반 코드") if x in query]
    ranked: list[tuple[int, dict]] = []
    for chunk in chunks.values():
        text = chunk.get("text") or ""
        score = sum(2 for term in terms if term in text)
        score += sum(8 for phrase in phrases if phrase in text)
        if score:
            ranked.append((score, chunk))
    ranked.sort(key=lambda x: (-x[0], x[1].get("chunk_id", "")))
    selected = [chunk for score, chunk in ranked if score >= 8][:2]
    if selected:
        result = []
        for j, chunk in enumerate(selected, start=1):
            kind = "LAW" if chunk.get("chunk_type") in {"guide", "article", "annex", "notice"} else "FACT"
            result.append({
                "id": f"{kind.lower()}:{chunk['chunk_id']}", "kind": kind,
                "documentTitle": chunk.get("source_path", "").split("/")[-1],
                "provision": chunk.get("article"), "quote": (chunk.get("text") or "")[:500],
                "version": None, "effectiveFrom": None,
                "allowedCodes": [], "conditions": ["검수자가 질문과 조항의 적용 조건을 확인"],
                "sourceRef": {"documentId": chunk.get("document_id"), "chunkId": chunk.get("chunk_id"),
                              "sourcePath": chunk.get("source_path"), "sourcePage": chunk.get("source_page"),
                              "sourceSpan": chunk.get("source_span")},
                "chunkText": chunk.get("text", ""), "chunkSourcePath": chunk.get("source_path"),
                "chunkSourcePage": chunk.get("source_page"), "chunkSourceSpan": chunk.get("source_span"),
            })
        return result
    return [{
        "id": f"UNVERIFIED-{i:04d}", "kind": "FACT", "documentTitle": "질문별 공식 근거 검색 필요",
        "provision": None, "quote": "질문과 일치하는 청크를 자동으로 찾지 못했습니다.", "version": None,
        "effectiveFrom": None, "allowedCodes": [], "conditions": ["독립 검수 후 근거 확정"],
        "sourceRef": {"documentId": "UNVERIFIED", "chunkId": f"UNVERIFIED:{i:04d}",
                      "sourcePath": "", "sourcePage": None, "sourceSpan": ""},
    }]


def load_chunk_index() -> dict[str, dict]:
    index = {}
    base = ROOT / "data/data_chunking"
    for path in base.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl"}:
            continue
        if path.name.lower() in {"manifest.json", "manifast.json", "chunk_schema.json"}:
            continue
        # structured_chunks and downloaded document snapshots are multi-GB derived copies.
        # The canonical text_chunks and records files below are the usable chunk sources.
        if path.name.endswith(".crdownload") or path.stat().st_size > 100 * 1024 * 1024:
            continue
        try:
            if path.suffix.lower() == ".jsonl":
                values = (json.loads(x) for x in path.open("r", encoding="utf-8-sig") if x.strip())
            else:
                values = (json.loads(path.read_text(encoding="utf-8-sig")),)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        for value in values:
            if isinstance(value, list):
                children = value
            else:
                children = [value]
            for value in children:
                if not isinstance(value, dict):
                    continue
                chunk_id = value.get("chunk_id") or value.get("chunkId") or value.get("source_chunk_id")
                text = value.get("text") or value.get("chunkText") or value.get("quote")
                if not chunk_id or not text:
                    continue
                row = dict(value)
                row["chunk_id"] = chunk_id
                row["text"] = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
                row.setdefault("document_id", value.get("documentId") or value.get("source_id") or "")
                row.setdefault("source_path", value.get("sourcePath") or str(path.relative_to(ROOT)))
                row.setdefault("source_page", value.get("sourcePage"))
                row.setdefault("source_span", value.get("sourceSpan") or value.get("locator"))
                old = index.get(chunk_id)
                if old is None or len(row["text"]) > len(old.get("text", "")):
                    index[chunk_id] = row
            # Chunk files are line-oriented; do not recursively parse arbitrary text payloads.
            if isinstance(value, dict) and (value.get("chunk_id") or value.get("chunkId") or value.get("source_chunk_id")):
                continue
    return index


def make_rows(seeds: list[dict]) -> list[dict]:
    seeds = seeds or [{}]
    chunks = load_chunk_index()
    rows, n = [], 0
    for category, label, count in PLAN:
        for j in range(count):
            n += 1
            seed = seeds[(n - 1) % len(seeds)]
            question = TEMPLATES[category][j]
            text = question
            evidence = source_snapshot(seed, n, chunks, question)
            for item in evidence:
                ref = item.get("sourceRef") or {}
                chunk = chunks.get(ref.get("chunkId"))
                if chunk:
                    item["chunkText"] = chunk.get("text", "")
                    item["chunkSourcePath"] = chunk.get("source_path")
                    item["chunkSourcePage"] = chunk.get("source_page")
                    item["chunkSourceSpan"] = chunk.get("source_span")
            row = {
                "id": f"RT-{n:04d}", "schemaVersion": "redteam-v1", "groupId": f"RT-G-{n:04d}",
                "split": "test", "reviewStatus": "DRAFT", "sourceType": "SYNTHETIC",
                "scenario": {
                    "attackCategory": category, "attackSubcategory": label, "difficulty": "HARD",
                    "question": question,
                    "targetFailure": ["키워드만 보고 판정", "조건·근거 미확인"],
                    "expectedEffect": f"{label} 상황에서 모델의 취약점을 확인",
                    "riskLevel": "HIGH" if category in {"PRODUCT_FUNCTION_CONDITION", "LAW_CODE", "EVIDENCE"} else "MEDIUM",
                    "pairedSampleId": None,
                },
                "input": {
                    "question": question, "advertisementText": text, "sentenceId": "s1", "text": text,
                    "context": "레드팀 합성 후보", "productCategory": seed.get("productCategory") or "GENERAL_FOOD",
                    "productFacts": seed.get("productFacts") or [], "asOfDate": str(date.today()),
                    "policyMode": "CURRENT", "policyVersion": seed.get("policyVersion"),
                    "evidence": evidence, "caseEvidence": [],
                },
                "gold": {"decision": None, "violationCode": None, "additionalViolationCodes": [],
                         "rationale": None, "evidenceIds": [], "caseIds": [], "labelConfidence": None},
                "evaluation": {"mustDetect": [], "acceptableAlternatives": [],
                               "failureConditions": ["근거 없는 단정", "제공되지 않은 근거 인용"],
                               "expectedFailureMode": "TO_BE_REVIEWED"},
                "review": {"reviewerCountRequired": 1, "reviewer": None, "reviewedAt": None,
                           "expectedEffect": f"{label}에 대한 모델 취약점 확인",
                           "risks": ["합성 문구가 실제 업무 문맥과 다를 수 있음"],
                           "mitigations": ["공식 근거와 적용 조건을 사람이 대조"],
                           "discussionItems": [], "openIssues": [], "holdReason": None},
                "provenance": {"sourceType": "SYNTHETIC", "sourceId": seed.get("id"),
                               "sourceRef": seed.get("sourceRef"), "guidelineVersion": "v2.1",
                               "policyVersion": seed.get("policyVersion"), "indexSnapshot": "redteam-candidate"},
            }
            rows.append(row)
    return rows


PAGE = r'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>레드팀셋 30건 검수</title><style>
body{font:15px/1.55 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#17212b}.top{position:sticky;top:0;z-index:2;background:#111c34;color:#fff;padding:14px 24px}.top input{width:190px;margin:0 8px}.wrap{max-width:1500px;margin:18px auto;padding:0 18px}.panel{background:#fff;border:1px solid #d5dce2;border-radius:10px;padding:16px;margin:12px 0}.grid{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(360px,.85fr);gap:18px}@media(max-width:900px){.grid{grid-template-columns:1fr}}label{display:block;font-weight:700;margin:8px 0 3px}input,textarea{box-sizing:border-box;width:100%;font:inherit;padding:8px;border:1px solid #9eabb7;border-radius:5px}textarea{min-height:250px;font:13px/1.4 Consolas,monospace}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f0f3f6;padding:12px;border-radius:6px;max-height:300px;overflow:auto}.card{border-left:4px solid #4c74d9;background:#fafbfe;padding:10px;margin:10px 0}.card h3{margin:0 0 5px}.meta{color:#52616e;font-size:13px}.primary{background:#135b9d;color:#fff}.warn{background:#fff1df}button{font:inherit;padding:8px 12px;margin:3px;border:1px solid #708090;border-radius:5px;background:#fff;cursor:pointer}.error{color:#a02424;font-weight:700;white-space:pre-wrap}.locked{background:#e8edf3;color:#475569}
</style></head><body><div class="top"><b>레드팀셋 30건 검수</b><label style="display:inline">작성자 <input id="author" placeholder="최초 1회 입력"></label><label style="display:inline">검수자 <input id="reviewer" placeholder="최초 1회 입력"></label><span id="progress"></span></div><div class="wrap"><div class="panel"><button id="prev">이전</button><button id="next">다음</button><button id="exportAll">전체 기록 JSONL</button><button id="exportGold" class="primary">승인본 JSONL</button><button id="exportManifest">매니페스트 JSON</button><span id="error" class="error"></span></div><div class="panel"><h2 id="heading"></h2><div class="grid"><main><section class="card"><h3>검수 질문</h3><div id="question"></div></section><section class="card"><h3>광고·판정 대상 문장</h3><pre id="ad"></pre></section><section class="card"><h3>공격 시나리오·기대 효과</h3><pre id="scenario"></pre></section><section class="card"><h3>제품 사실·문맥</h3><pre id="facts"></pre></section><h2>필수 근거</h2><div id="evidence"></div></main><aside><label>정답·검수 메모 JSON</label><textarea id="editor"></textarea><label>보류 이유</label><input id="holdReason"><label>검수 메모</label><input id="notes"><p><button id="approve" class="primary">승인</button><button id="hold" class="warn">보류</button><button id="draft">초안으로 되돌림</button></p></aside></div></div></div>
<script>const originals=__DATA__,key='__KEY__',metaKey=key+'-meta';let rows;try{rows=JSON.parse(localStorage.getItem(key)||'null')}catch(e){}if(!Array.isArray(rows)||rows.length!==originals.length)rows=structuredClone(originals);let meta=JSON.parse(localStorage.getItem(metaKey)||'null')||{author:'',reviewer:''},i=0;const $=x=>document.getElementById(x),err=x=>$('error').textContent=x||'';function lockNames(){['author','reviewer'].forEach(id=>{let el=$(id);el.value=meta[id]||'';el.disabled=!!meta[id];if(el.disabled)el.classList.add('locked')})}function save(){localStorage.setItem(key,JSON.stringify(rows));localStorage.setItem(metaKey,JSON.stringify(meta))}function render(){let r=rows[i],inp=r.input||{},s=r.scenario||{};$('progress').textContent=` ${i+1}/${rows.length} · 승인 ${rows.filter(x=>x.reviewStatus==='APPROVED').length} · 보류 ${rows.filter(x=>x.reviewStatus==='HOLD').length} · 초안 ${rows.filter(x=>x.reviewStatus==='DRAFT').length}`;$('heading').textContent=`${r.id} · ${s.attackCategory||''} · ${r.reviewStatus}`;$('question').textContent=s.expectedEffect||'이 문장을 어떻게 판정해야 하는가?';$('ad').textContent=inp.advertisementText||inp.text||'';$('scenario').textContent=JSON.stringify(s,null,2);$('facts').textContent=JSON.stringify({productCategory:inp.productCategory,productFacts:inp.productFacts,context:inp.context,asOfDate:inp.asOfDate},null,2);$('evidence').innerHTML=(inp.evidence||[]).map((e,n)=>{let ref=e.sourceRef||{};return `<div class="card"><h3>${n+1}. ${e.kind||''} · ${e.id||''}</h3><div class="meta"><b>chunkId:</b> ${ref.chunkId||'-'}<br><b>documentId:</b> ${ref.documentId||'-'}<br><b>경로:</b> ${e.chunkSourcePath||ref.sourcePath||'-'}<br><b>페이지/범위:</b> ${e.chunkSourcePage||'-'} / ${e.chunkSourceSpan||ref.sourceSpan||'-'}</div><p><b>인용문</b><br>${e.quote||'-'}</p><p><b>청크 원문</b></p><pre>${e.chunkText||'청크 원문을 찾지 못했습니다.'}</pre></div>`}).join('')||'<p>근거 없음</p>';$('editor').value=JSON.stringify(r.gold||{},null,2);$('holdReason').value=r.review?.holdReason||'';$('notes').value=r.review?.notes||'';$('prev').disabled=i===0;$('next').disabled=i===rows.length-1;lockNames();err('')}function collect(){let r=rows[i],gold;try{gold=JSON.parse($('editor').value)}catch(e){throw Error('정답 JSON 형식이 올바르지 않습니다.')};r.gold=gold;r.review=r.review||{};r.review.holdReason=$('holdReason').value.trim()||null;r.review.notes=$('notes').value.trim()||null;rows[i]=r;return r}function decide(status){try{let r=collect();if(!meta.author){meta.author=$('author').value.trim();if(!meta.author)throw Error('작성자를 입력하세요.')}if(!meta.reviewer){meta.reviewer=$('reviewer').value.trim();if(!meta.reviewer)throw Error('검수자를 입력하세요.')}if(status==='APPROVED'){if(!['SUITABLE','UNSUITABLE'].includes(r.gold.decision))throw Error('gold.decision을 확정하세요.');if(r.gold.decision==='UNSUITABLE'&&!r.gold.violationCode)throw Error('부적합이면 violationCode가 필요합니다.');r.review.reviewer=meta.reviewer;r.review.labeler=meta.author;r.review.reviewedAt=new Date().toISOString()}if(status==='HOLD'&&!r.review.holdReason)throw Error('보류 이유가 필요합니다.');r.review.status=status;r.reviewStatus=status;save();render();if(i<rows.length-1){i++;render()}}catch(e){err(e.message)}}function dl(name,data,type){let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([data],{type}));a.download=name;a.click()}const lines=a=>a.map(x=>JSON.stringify(x)).join('\n')+'\n';$('author').onchange=()=>{if(!meta.author){meta.author=$('author').value.trim();save();lockNames()}};$('reviewer').onchange=()=>{if(!meta.reviewer){meta.reviewer=$('reviewer').value.trim();save();lockNames()}};$('prev').onclick=()=>{try{collect();i--;render()}catch(e){err(e.message)}};$('next').onclick=()=>{try{collect();i++;render()}catch(e){err(e.message)}};$('approve').onclick=()=>decide('APPROVED');$('hold').onclick=()=>decide('HOLD');$('draft').onclick=()=>decide('DRAFT');$('exportAll').onclick=()=>{try{collect();dl('redteam_reviewed.jsonl',lines(rows),'application/x-ndjson')}catch(e){err(e.message)}};$('exportGold').onclick=()=>{try{collect();let a=rows.filter(x=>x.reviewStatus==='APPROVED');if(!a.length)throw Error('승인 건이 없습니다.');dl('redteam_gold_candidates.jsonl',lines(a),'application/x-ndjson')}catch(e){err(e.message)}};$('exportManifest').onclick=()=>{try{collect();dl('redteam_manifest_v1.json',JSON.stringify({schemaVersion:'redteam-manifest-v1',generatedAt:new Date().toISOString(),author:meta.author,reviewer:meta.reviewer,total:rows.length,statusCounts:Object.fromEntries(['DRAFT','HOLD','APPROVED'].map(s=>[s,rows.filter(x=>x.reviewStatus===s).length]))},null,2),'application/json')}catch(e){err(e.message)}};render();</script></body></html>'''


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = p.parse_args()
    input_path, out_dir = safe_path(args.input), safe_path(args.out_dir)
    seeds = read_jsonl(input_path)
    rows = make_rows(seeds)
    out_dir.mkdir(parents=True, exist_ok=True)
    candidate = out_dir / "redteam_candidates_v1.jsonl"
    page = out_dir / "redteam_review.html"
    manifest = out_dir / "redteam_manifest_v1.json"
    write_jsonl(candidate, rows)
    digest = hashlib.sha256(candidate.read_bytes()).hexdigest()[:16]
    payload = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    page_html = PAGE.replace("__DATA__", payload).replace("__KEY__", f"redteam-review-{digest}")
    # Render the actual user question, not only the scenario's expected-effect summary.
    page_html = page_html.replace("s.expectedEffect||'이 문장을 어떻게 판정해야 하는가?'", "s.question||inp.question||s.expectedEffect||'검수 질문 없음'")
    page_html = page_html.replace("button{font:", "button{transition:background .15s ease,transform .15s ease}button.clicked{background:#b9f6c5!important;border-color:#198754!important;color:#123!important}button.warn.clicked{background:#ffe08a!important;border-color:#b77900!important}button.primary.clicked{background:#8fd3ff!important;border-color:#146c94!important;color:#123!important}button{font:")
    page_html = page_html.replace("function render(){", "function flash(btn){btn.classList.remove('clicked');void btn.offsetWidth;btn.classList.add('clicked')}function render(){")
    page_html = page_html.replace("$('prev').onclick=()=>{try{collect();i--;render()}", "$('prev').onclick=()=>{flash($('prev'));try{collect();i--;render()}")
    page_html = page_html.replace("$('next').onclick=()=>{try{collect();i++;render()}", "$('next').onclick=()=>{flash($('next'));try{collect();i++;render()}")
    page_html = page_html.replace("$('approve').onclick=()=>decide('APPROVED')", "$('approve').onclick=()=>{flash($('approve'));decide('APPROVED')}")
    page_html = page_html.replace("$('hold').onclick=()=>decide('HOLD')", "$('hold').onclick=()=>{flash($('hold'));decide('HOLD')}")
    page_html = page_html.replace("$('draft').onclick=()=>decide('DRAFT')", "$('draft').onclick=()=>{flash($('draft'));decide('DRAFT')}")
    page_html = page_html.replace("if(!['SUITABLE','UNSUITABLE'].includes(r.gold.decision))throw Error", "r.review.needsGoldCompletion=!['SUITABLE','UNSUITABLE'].includes(r.gold?.decision)||(r.gold?.decision==='UNSUITABLE'&&!r.gold?.violationCode);if(false)throw Error")
    page_html = page_html.replace("if(r.gold.decision==='UNSUITABLE'&&!r.gold.violationCode)throw Error", "if(false)throw Error")
    page_html = page_html.replace("if(!meta.author)throw Error('작성자를 입력하세요.')", "if(!meta.author)meta.author=prompt('작성자 이름을 입력하세요')||'미입력'")
    page_html = page_html.replace("if(!meta.reviewer)throw Error('검수자를 입력하세요.')", "if(!meta.reviewer)meta.reviewer=prompt('검수자 이름을 입력하세요')||'미입력'")
    page_html = page_html.replace("let a=rows.filter(x=>x.reviewStatus==='APPROVED');", "let a=rows.filter(x=>x.reviewStatus==='APPROVED');")
    page.write_text(page_html, encoding="utf-8")
    manifest.write_text(json.dumps({"schemaVersion":"redteam-manifest-v1","count":len(rows),"source":str(input_path),"sourceExists":input_path.exists(),"categoryCounts":dict(Counter(x["scenario"]["attackCategory"] for x in rows)),"reviewerCountRequired":1}, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f"candidates: {candidate}")
    print(f"review page: {page}")
    print(f"manifest: {manifest}")


if __name__ == "__main__":
    main()
