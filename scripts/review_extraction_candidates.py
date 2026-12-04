"""Generate a local, editable review page for extraction gold candidates.

Run: uv run python scripts/review_extraction_candidates.py
Open the printed HTML path in a browser. The page never calls an API.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data/data_evaluation/extraction_candidates_v1.jsonl"
DEFAULT_OUTPUT = ROOT / "data/data_evaluation/extraction_eval/review_extraction_candidates.html"


def load_candidates(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate candidate IDs")
    return rows


PAGE = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>개체·관계 추출 검수</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;max-width:1200px;margin:24px auto;padding:0 18px;color:#17212b;background:#f6f8fa}
h1{margin-bottom:4px}p{margin:6px 0 18px}.panel{background:white;border:1px solid #d5dce2;border-radius:10px;padding:16px;margin:14px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:850px){.grid{grid-template-columns:1fr}}
label{display:block;font-weight:650;margin:8px 0 3px}input,textarea{font:inherit;box-sizing:border-box;width:100%;padding:8px;border:1px solid #9eabb7;border-radius:5px}
textarea{min-height:170px;font:13px/1.5 Consolas,monospace}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f4f6;padding:12px;border-radius:6px;max-height:420px;overflow:auto}
button{font:inherit;padding:8px 12px;margin:4px 5px 4px 0;border:1px solid #708090;border-radius:5px;background:white;cursor:pointer}
button.primary{background:#135b9d;color:white;border-color:#135b9d}button.warn{background:#fff1df}.muted{color:#52616e;font-size:14px}.error{color:#a02424;font-weight:650;white-space:pre-wrap}
</style></head><body>
<h1>개체·관계 추출 검수</h1>
<p><a href="../model_review/review_model_candidates.html">학습·평가 후보 검수 →</a></p>
<p class="muted">원문을 먼저 읽고 개체·관계를 확인하세요. 승인 버튼은 사람의 검수 기록입니다. 변경 내용은 이 브라우저에 임시 저장되며, 작업을 마치면 두 JSONL 파일을 내려받으세요.</p>
<div class="panel grid"><div><label for="author">책임 작성자 (사람)</label><input id="author" placeholder="이름 또는 팀 식별자"></div><div><label for="reviewer">독립 검수자 (사람)</label><input id="reviewer" placeholder="작성자와 다른 사람"></div></div>
<div class="panel"><span id="progress"></span><br><button id="prev">이전</button><button id="next">다음</button><button id="exportAll">전체 검수 기록 내려받기</button><button id="exportGold" class="primary">승인본 내려받기</button><p class="muted">승인본에는 APPROVED만 들어갑니다. 전체 검수 기록에는 DRAFT·HOLD·APPROVED가 함께 남습니다. 두 파일을 각각 내려받으세요.</p><div id="error" class="error"></div></div>
<div class="panel"><h2 id="heading"></h2><div id="source" class="muted"></div><label>원문</label><pre id="inputText"></pre><div class="grid"><div><label for="entities">개체 JSON 배열</label><textarea id="entities"></textarea></div><div><label for="relationships">관계 JSON 배열</label><textarea id="relationships"></textarea></div></div><label for="holdReason">보류 이유 (보류할 때 필수)</label><input id="holdReason"><label for="notes">검수 메모</label><input id="notes"><p><button id="approve" class="primary">이 건 승인</button><button id="hold" class="warn">이 건 보류</button><button id="draft">DRAFT로 되돌림</button></p></div>
<script>
const originals = __DATA__;
const storageKey = '__STORAGE_KEY__';
let rows;
try { rows = JSON.parse(localStorage.getItem(storageKey) || 'null') || structuredClone(originals); }
catch { rows = structuredClone(originals); }
let index = 0;
const $ = id => document.getElementById(id);
const err = msg => { $('error').textContent = msg || ''; };
function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(rows)); } catch { err('브라우저 임시 저장에 실패했습니다. 지금 결과 파일을 내려받으세요.'); }
}
function render() {
  const r = rows[index];
  $('progress').textContent = `${index+1}/${rows.length} · 승인 ${rows.filter(x=>x.reviewStatus==='APPROVED').length} · 보류 ${rows.filter(x=>x.reviewStatus==='HOLD').length} · 초안 ${rows.filter(x=>x.reviewStatus==='DRAFT').length}`;
  $('heading').textContent = `${r.id} · ${r.route} · ${r.reviewStatus}`;
  $('source').textContent = `${r.sourceRef.pathOrUrl} | ${r.sourceRef.locator} | ${r.sourceRef.chunkId}`;
  $('inputText').textContent = r.inputText;
  $('entities').value = JSON.stringify(r.entities, null, 2);
  $('relationships').value = JSON.stringify(r.relationships, null, 2);
  $('holdReason').value = r.holdReason || '';
  $('notes').value = r.notes || '';
  $('prev').disabled = index === 0; $('next').disabled = index === rows.length-1;
  err('');
}
function collect() {
  const old = rows[index];
  const r = {...old, entities:JSON.parse($('entities').value), relationships:JSON.parse($('relationships').value), holdReason:$('holdReason').value.trim()||null, notes:$('notes').value.trim()||null};
  if (!Array.isArray(r.entities) || !Array.isArray(r.relationships)) throw Error('개체와 관계는 JSON 배열이어야 합니다.');
  const ids = new Set(); const types = new Map();
  for (const e of r.entities) {
    if (!e.mentionId || ids.has(e.mentionId)) throw Error('개체 mentionId가 비었거나 중복됐습니다.');
    ids.add(e.mentionId); types.set(e.mentionId,e.entityType);
    if (e.spanSource === 'SOURCE_REF') {
      if (e.start !== null || e.end !== null) throw Error(`${e.mentionId}: SOURCE_REF의 위치는 null이어야 합니다.`);
    } else if (r.inputText.slice(e.start,e.end) !== e.text) throw Error(`${e.mentionId}: 원문 스팬이 일치하지 않습니다.`);
  }
  for (const rel of r.relationships) {
    if (!types.has(rel.subjectMentionId)||!types.has(rel.objectMentionId)) throw Error('관계의 양 끝 mentionId가 개체 목록에 없습니다.');
    if (r.inputText.slice(rel.evidenceStart,rel.evidenceEnd)!==rel.evidenceQuote) throw Error('관계의 근거 인용과 원문 위치가 다릅니다.');
  }
  rows[index]=r; save(); return r;
}
function decide(status) {
  try {
    const r=collect();
    if (status==='APPROVED') {
      const author=$('author').value.trim(), reviewer=$('reviewer').value.trim();
      if (!author||!reviewer||author===reviewer) throw Error('서로 다른 사람인 책임 작성자와 독립 검수자를 입력하세요.');
      r.labeler=author; r.reviewer=reviewer; r.reviewedAt=new Date().toLocaleDateString('sv-SE'); r.guidelineVersion='v2.0'; r.holdReason=null;
    } else if (status==='HOLD') {
      if (!r.holdReason) throw Error('보류 이유와 추가 확인 사항을 입력하세요.');
      r.reviewer=$('reviewer').value.trim()||null; r.reviewedAt=r.reviewer?new Date().toLocaleDateString('sv-SE'):null;
    } else { r.reviewer=null; r.reviewedAt=null; }
    r.reviewStatus=status; save(); render();
    if (index<rows.length-1) { index++; render(); }
  } catch(e) { err(e.message); }
}
function download(name, data) {
  const url=URL.createObjectURL(new Blob([data],{type:'application/x-ndjson;charset=utf-8'}));
  const a=document.createElement('a'); a.href=url; a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$('prev').onclick=()=>{try{collect();index--;render();}catch(e){err(e.message)}};
$('next').onclick=()=>{try{collect();index++;render();}catch(e){err(e.message)}};
$('approve').onclick=()=>decide('APPROVED'); $('hold').onclick=()=>decide('HOLD'); $('draft').onclick=()=>decide('DRAFT');
const lines=a=>a.map(x=>JSON.stringify(x)).join('\n')+'\n';
$('exportAll').onclick=()=>{try{collect();download('extraction_candidates_reviewed.jsonl',lines(rows));}catch(e){err(e.message)}};
$('exportGold').onclick=()=>{try{collect();const approved=rows.filter(x=>x.reviewStatus==='APPROVED');if(!approved.length)throw Error('승인된 건이 없습니다.');download('extraction_gold_v1.jsonl',lines(approved));}catch(e){err(e.message)}};
render();
</script></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    rows = load_candidates(args.input)
    payload = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    import hashlib
    key = hashlib.sha256(args.input.read_bytes()).hexdigest()[:16]
    page = PAGE.replace("__DATA__", payload).replace("__STORAGE_KEY__", f"extraction-review-{key}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(page, encoding="utf-8")
    print(f"Created {args.output.resolve()} ({len(rows)} candidates)")


if __name__ == "__main__":
    main()
