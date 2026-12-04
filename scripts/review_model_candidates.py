"""Create a local model-label review page and finalize its reviewed JSONL export.

Generate: python scripts/review_model_candidates.py generate --extra-eval PATH
Finalize: python scripts/review_model_candidates.py finalize --input REVIEWED.jsonl

This tool never modifies the source candidate files or existing train/eval files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.supervisor.violation_codes import VIOLATION_CODES  # noqa: E402

EVAL = ROOT / "data/data_evaluation"
DEFAULT_PAGE = EVAL / "model_review/review_model_candidates.html"
DEFAULT_OUT = EVAL / "model_review/finalized"
DEFAULT_EXTRA_EVAL = EVAL / "model_review/eval_candidates_source.jsonl"
DEFAULT_FILES = (
    EVAL / "model_train_candidates_v1.jsonl",
    EVAL / "validation_v2.jsonl",
    EVAL / "test_v2.jsonl",
)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def validate_group_splits(rows: list[dict]) -> list[str]:
    errors = []
    ids = [row.get("id") for row in rows]
    if len(ids) != len(set(ids)):
        errors.append("중복 ID가 있습니다")
    splits: dict[str, set[str]] = {}
    for row in rows:
        splits.setdefault(row.get("groupId"), set()).add(row.get("split"))
    for group, values in splits.items():
        if len(values) > 1:
            errors.append(f"{group}: 학습·검증·시험 분할이 섞였습니다")
    texts: dict[str, set[str]] = {}
    for row in rows:
        text = "".join((row.get("text") or "").split())
        if text:
            texts.setdefault(text, set()).add(row.get("split"))
    for text, values in texts.items():
        if len(values) > 1:
            errors.append(f"같은 광고 문구가 여러 분할에 있습니다: {text[:40]}")
    return errors


def validate_approved(row: dict) -> list[str]:
    errors = []
    ident = row.get("id", "?")
    def bad(message: str) -> None:
        errors.append(f"{ident}: {message}")
    if row.get("_reviewedInTool") is not True:
        bad("이 검수 화면에서 재승인한 기록이 없습니다")
    if not row.get("labeler") or not row.get("reviewer") or row["labeler"] == row["reviewer"]:
        bad("서로 다른 사람인 책임 작성자·독립 검수자가 필요합니다")
    if not row.get("reviewedAt"):
        bad("검수 날짜가 없습니다")
    if row.get("split") not in {"train", "validation", "test"}:
        bad("분할이 올바르지 않습니다")
    if not row.get("text") or row["text"] not in (row.get("advertisementText") or ""):
        bad("판정 문장이 광고 원문에 없습니다")
    if row.get("productCategory") not in {"GENERAL_FOOD", "HEALTH_FUNCTIONAL_FOOD", "CHILDREN_PREFERRED_FOOD"}:
        bad("제품 유형이 올바르지 않습니다")
    decision = row.get("decision")
    code = row.get("violationCode")
    if decision == "SUITABLE":
        if code is not None or row.get("additionalViolationCodes") or row.get("candidateCodes"):
            bad("적합 판정에는 위반 코드가 없어야 합니다")
    elif decision == "UNSUITABLE":
        if not code:
            bad("부적합 판정에 대표 위반 코드가 없습니다")
        if code not in VIOLATION_CODES:
            bad("허용 목록에 없는 위반 코드입니다")
        if code not in (row.get("candidateCodes") or []):
            bad("대표 위반 코드가 후보 코드에 없습니다")
    else:
        bad("판정은 SUITABLE 또는 UNSUITABLE이어야 합니다")
    evidence = row.get("evidenceSnapshot") or []
    by_id = {item.get("id"): item for item in evidence}
    if len(by_id) != len(evidence):
        bad("근거 ID가 중복됐습니다")
    for value in row.get("evidenceIds") or []:
        if value not in by_id or by_id[value].get("kind") == "CASE":
            bad(f"evidenceIds의 {value}가 근거 목록에 없거나 CASE입니다")
    for value in row.get("caseIds") or []:
        if value not in by_id or by_id[value].get("kind") != "CASE":
            bad(f"caseIds의 {value}가 CASE 근거가 아닙니다")
    if decision == "UNSUITABLE" and not any(
        by_id.get(value, {}).get("kind") == "LAW" and code in (by_id[value].get("allowedCodes") or [])
        for value in row.get("evidenceIds") or []
    ):
        bad("대표 위반 코드를 허용하는 LAW 근거가 없습니다")
    if not row.get("asOfDate") or not row.get("policyVersion") or not row.get("indexSnapshot"):
        bad("기준일·법령 버전·색인 버전 중 빠진 값이 있습니다")
    return errors


PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>학습·평가 후보 검수</title><style>
body{font:16px/1.5 system-ui,sans-serif;max-width:1300px;margin:24px auto;padding:0 18px;color:#17212b;background:#f6f8fa}
a{color:#135b9d}.panel{background:#fff;border:1px solid #d5dce2;border-radius:9px;padding:16px;margin:14px 0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:850px){.grid{grid-template-columns:1fr}}
label{display:block;font-weight:650;margin:8px 0 4px}input,textarea{box-sizing:border-box;width:100%;padding:8px;border:1px solid #9eabb7;border-radius:5px;font:inherit}textarea{font:13px/1.45 Consolas,monospace;min-height:430px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f4f6;padding:12px;border-radius:6px;max-height:360px;overflow:auto}button{font:inherit;padding:8px 12px;margin:4px 5px 4px 0;border:1px solid #708090;border-radius:5px;background:#fff;cursor:pointer}button.primary{background:#135b9d;color:#fff;border-color:#135b9d}.muted{color:#52616e;font-size:14px}.error{color:#a02424;font-weight:650;white-space:pre-wrap}
</style></head><body>
<p><a href="../extraction_eval/review_extraction_candidates.html">← 개체·관계 추출 검수</a></p><h1>학습·평가 후보 검수</h1>
<p>기존 학습 66건과 새 평가 후보를 함께 검수합니다. 기존 APPROVED도 이 화면에서 다시 승인해야 새 산출물에 들어갑니다. 원문·제품 사실·법령 근거를 사람이 대조하세요.</p>
<div class="panel grid"><div><label for="author">책임 작성자 (사람)</label><input id="author" placeholder="이름 또는 팀 식별자"></div><div><label for="reviewer">독립 검수자 (사람)</label><input id="reviewer" placeholder="작성자와 다른 사람"></div></div>
<div class="panel"><strong id="progress"></strong><br><button id="prev">이전</button><button id="next">다음</button><button id="jumpTrain">학습 첫 건</button><button id="jumpValidation">검증 첫 건</button><button id="jumpTest">시험 첫 건</button><div class="grid"><div><label for="jumpId">ID로 이동</label><input id="jumpId" placeholder="예: M0201"></div><div><label>&nbsp;</label><button id="jumpButton">이동</button></div></div><button id="exportAll">전체 검수 기록</button><button id="exportApproved" class="primary">통합 승인 라벨</button><button id="exportTrain">학습 승인본</button><button id="exportValidation">검증 승인본</button><button id="exportTest">시험 승인본</button><p class="muted">각 파일에는 이 화면에서 사람이 승인한 건만 들어갑니다. 전체 검수 기록을 받은 뒤 `finalize` 명령으로 한 번 더 검사하고 manifest를 만드세요. 시험셋 라벨은 모델 선택·튜닝에 사용하지 마세요.</p><div class="error" id="error"></div></div>
<div class="panel"><h2 id="heading"></h2><div id="source" class="muted"></div><h3>판정 대상</h3><pre id="ad"></pre><div class="grid"><div><h3>제품 사실</h3><pre id="facts"></pre></div><div><h3>근거</h3><pre id="evidence"></pre></div></div><label for="editor">후보 레코드 JSON — 판정·코드·근거를 수정할 수 있습니다</label><textarea id="editor" spellcheck="false"></textarea><label for="holdReason">보류 이유 (보류 시 필수)</label><input id="holdReason"><p><button id="approve" class="primary">검토 후 승인</button><button id="hold">보류</button><button id="draft">미검수로 되돌림</button></p></div>
<script>
const originals=__DATA__, storageKey='__STORAGE_KEY__';
let rows;
try { rows=JSON.parse(localStorage.getItem(storageKey)||'null'); } catch {}
if (!Array.isArray(rows)||rows.length!==originals.length) rows=originals.map(x=>({...x,reviewStatus:x.reviewStatus==='HOLD'?'HOLD':'DRAFT',reviewer:null,reviewedAt:null,_reviewedInTool:false}));
let index=0;
const $=id=>document.getElementById(id), error=message=>$('error').textContent=message||'';
function save(){try{localStorage.setItem(storageKey,JSON.stringify(rows))}catch{error('브라우저 저장에 실패했습니다. 검수 기록을 지금 내려받으세요.')}}
function render(){const r=rows[index], old=originals[index];
 $('progress').textContent=`${index+1}/${rows.length} · 승인 ${rows.filter(x=>x.reviewStatus==='APPROVED').length} · 보류 ${rows.filter(x=>x.reviewStatus==='HOLD').length} · 미검수 ${rows.filter(x=>x.reviewStatus==='DRAFT').length}`;
 $('heading').textContent=`${r.id} · ${r.split} · ${r.reviewStatus} (기존 ${old.reviewStatus})`;
 $('source').textContent=`${r.sourceRef?.pathOrUrl||''} | ${r.sourceRef?.locator||''} | ${r.groupId||''}`;
 $('ad').textContent=r.advertisementText||r.text||'';
 $('facts').textContent=JSON.stringify({productCategory:r.productCategory,recognitionNo:r.recognitionNo,productFacts:r.productFacts},null,2);
 $('evidence').textContent=(r.evidenceSnapshot||[]).map(x=>`${x.id} [${x.kind}] ${x.provision||''}\n허용 코드: ${(x.allowedCodes||[]).join(', ')}\n${x.quote||''}`).join('\n\n')||'(없음)';
 $('editor').value=JSON.stringify(r,null,2);$('holdReason').value=r.holdReason||'';
 $('prev').disabled=index===0;$('next').disabled=index===rows.length-1;error('');
}
function collect(){const edited=JSON.parse($('editor').value), prior=rows[index];
 if(edited.id!==prior.id||edited.split!==prior.split||edited.groupId!==prior.groupId||edited.sourceRef?.chunkId!==prior.sourceRef?.chunkId)throw Error('ID·split·groupId·출처 청크는 이 화면에서 바꿀 수 없습니다.');
 if(!edited.text||!(edited.advertisementText||'').includes(edited.text))throw Error('판정 문장이 광고 원문에 없습니다.');
 edited.holdReason=$('holdReason').value.trim()||null;
 if(JSON.stringify(edited)!==JSON.stringify(prior)&&prior.reviewStatus==='APPROVED'){
   edited.reviewStatus='DRAFT';edited._reviewedInTool=false;edited.reviewer=null;edited.reviewedAt=null;
 }
 rows[index]=edited;save();return edited;
}
function checkApproval(r){if(!['SUITABLE','UNSUITABLE'].includes(r.decision))throw Error('승인하려면 판정을 확정하세요.');
 if(!['GENERAL_FOOD','HEALTH_FUNCTIONAL_FOOD','CHILDREN_PREFERRED_FOOD'].includes(r.productCategory))throw Error('제품 유형을 확인하세요.');
 if(r.decision==='SUITABLE'&&(r.violationCode!==null||(r.additionalViolationCodes||[]).length||(r.candidateCodes||[]).length))throw Error('적합 판정에는 위반 코드가 없어야 합니다.');
 if(r.decision==='UNSUITABLE'){if(!r.violationCode||(r.candidateCodes||[]).indexOf(r.violationCode)<0)throw Error('대표 코드가 후보 코드에 없습니다.');const evidence=(r.evidenceSnapshot||[]).filter(x=>(r.evidenceIds||[]).includes(x.id));if(!evidence.some(x=>x.kind==='LAW'&&(x.allowedCodes||[]).includes(r.violationCode)))throw Error('대표 코드를 허용하는 LAW 근거가 없습니다.');}
 const ids=new Set((r.evidenceSnapshot||[]).map(x=>x.id));for(const id of [...(r.evidenceIds||[]),...(r.caseIds||[])])if(!ids.has(id))throw Error(`근거 ID ${id}가 evidenceSnapshot에 없습니다.`);
 if(!r.asOfDate||!r.policyVersion||!r.indexSnapshot)throw Error('기준일·법령 버전·색인 버전이 필요합니다.');
}
function decide(status){try{const r=collect();if(status==='APPROVED'){
 checkApproval(r);const author=$('author').value.trim(),reviewer=$('reviewer').value.trim();if(!author||!reviewer||author===reviewer)throw Error('서로 다른 사람인 책임 작성자와 독립 검수자를 입력하세요.');
 r.labeler=author;r.reviewer=reviewer;r.reviewedAt=new Date().toLocaleDateString('sv-SE');r.guidelineVersion=r.guidelineVersion||'v2.0';r.holdReason=null;r._reviewedInTool=true;
 }else if(status==='HOLD'){if(!r.holdReason)throw Error('보류 이유와 필요한 확인 사항을 입력하세요.');r.reviewer=$('reviewer').value.trim()||null;r.reviewedAt=r.reviewer?new Date().toLocaleDateString('sv-SE'):null;
 }else{r.reviewer=null;r.reviewedAt=null;}
 if(status!=='APPROVED')r._reviewedInTool=false;
 r.reviewStatus=status;save();render();if(index<rows.length-1){index++;render()}
 }catch(e){error(e.message)}}
function download(name,data){const url=URL.createObjectURL(new Blob([data],{type:'application/x-ndjson;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
const jsonl=a=>a.map(x=>JSON.stringify(x)).join('\n')+'\n';
const clean=a=>a.map(({_reviewedInTool,...record})=>record);
function approvedFor(split){const approved=rows.filter(x=>x.reviewStatus==='APPROVED'&&(!split||x.split===split));
 if(!approved.length)throw Error(`${split||'전체'} 승인 건이 없습니다.`);
 for(const r of approved){checkApproval(r);if(r._reviewedInTool!==true||!r.labeler||!r.reviewer||r.labeler===r.reviewer||!r.reviewedAt)throw Error(`${r.id}: 검수자 기록을 확인하세요.`)}
 return approved;
}
$('prev').onclick=()=>{try{collect();index--;render()}catch(e){error(e.message)}};
$('next').onclick=()=>{try{collect();index++;render()}catch(e){error(e.message)}};
for(const [id,split] of [['jumpTrain','train'],['jumpValidation','validation'],['jumpTest','test']]){
 $(id).onclick=()=>{try{collect();index=rows.findIndex(x=>x.split===split);render()}catch(e){error(e.message)}};
}
$('jumpButton').onclick=()=>{try{collect();const target=rows.findIndex(x=>x.id.toLowerCase()===$('jumpId').value.trim().toLowerCase());if(target<0)throw Error('해당 ID를 찾을 수 없습니다.');index=target;render()}catch(e){error(e.message)}};
$('approve').onclick=()=>decide('APPROVED');$('hold').onclick=()=>decide('HOLD');$('draft').onclick=()=>decide('DRAFT');
$('exportAll').onclick=()=>{try{collect();download('model_candidates_reviewed.jsonl',jsonl(rows))}catch(e){error(e.message)}};
$('exportApproved').onclick=()=>{try{collect();download('model_gold_reviewed.jsonl',jsonl(clean(approvedFor(null))))}catch(e){error(e.message)}};
for(const [id,split] of [['exportTrain','train'],['exportValidation','validation'],['exportTest','test']]){
 $(id).onclick=()=>{try{collect();download(`${split}_approved.jsonl`,jsonl(clean(approvedFor(split))))}catch(e){error(e.message)}};
}
render();
</script></body></html>"""


def generate(paths: list[Path], out: Path) -> None:
    rows = []
    for path in paths:
        rows.extend(read_jsonl(path))
    errors = validate_group_splits(rows)
    if errors:
        raise ValueError("\n".join(errors))
    payload = json.dumps(rows, ensure_ascii=False).replace("<", "\\u003c")
    digest = hashlib.sha256("".join(hashlib.sha256(p.read_bytes()).hexdigest() for p in paths).encode()).hexdigest()[:16]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(PAGE.replace("__DATA__", payload).replace("__STORAGE_KEY__", f"model-review-{digest}"), encoding="utf-8")
    print(f"Created {out.resolve()} ({len(rows)} candidates: {dict(Counter(r['split'] for r in rows))})")


def build_model_inputs(gold: Path, out_dir: Path, index_version: str, tokenizer: str) -> None:
    venv_python = ROOT / ".venv/Scripts/python.exe"
    python = str(venv_python) if venv_python.exists() else sys.executable
    builds = (
        ("train", "retrieved", "train.jsonl"),
        ("validation", "retrieved", "validation.jsonl"),
        ("validation", "oracle", "eval-oracle.jsonl"),
        ("test", "retrieved", "test-retrieved.jsonl"),
        ("test", "oracle", "test-oracle.jsonl"),
    )
    split_counts = Counter(row["split"] for row in read_jsonl(gold))
    input_dir = out_dir / "model_inputs"
    input_dir.mkdir(exist_ok=True)
    for split, mode, name in builds:
        if not split_counts[split]:
            continue
        command = [python, "-m", "src.model.build_finetune_data", "--gold", str(gold),
                   "--split", split, "--mode", mode, "--out", str(input_dir / name),
                   "--tokenizer", tokenizer]
        if mode == "retrieved":
            command += ["--index-version", index_version]
        subprocess.run(command, cwd=ROOT, check=True)
    print(f"Model inputs and per-file manifests: {input_dir.resolve()}")


def finalize(path: Path, out_dir: Path, *, index_version: str | None = None,
             tokenizer: str | None = None) -> None:
    rows = read_jsonl(path)
    errors = validate_group_splits(rows)
    approved = [row for row in rows if row.get("reviewStatus") == "APPROVED"]
    for row in approved:
        errors.extend(validate_approved(row))
    if errors:
        raise ValueError("검수 결과 오류:\n" + "\n".join(errors))
    if not approved:
        raise ValueError("승인된 레코드가 없습니다")
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_rows = [{k: v for k, v in row.items() if k != "_reviewedInTool"} for row in rows]
    clean_approved = [row for row in clean_rows if row.get("reviewStatus") == "APPROVED"]
    write_jsonl(out_dir / "model_candidates_reviewed.jsonl", clean_rows)
    write_jsonl(out_dir / "model_gold_v1.jsonl", clean_approved)
    for split in ("train", "validation", "test"):
        write_jsonl(out_dir / f"{split}_approved.jsonl", [r for r in clean_approved if r["split"] == split])
    manifest = {
        "source": str(path.resolve()), "sourceSha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "statusCounts": dict(Counter(r.get("reviewStatus") for r in rows)),
        "approvedSplitCounts": dict(Counter(r["split"] for r in approved)),
        "approvedDecisions": dict(Counter(r["decision"] for r in approved)),
        "reviewers": sorted({r["reviewer"] for r in approved}),
        "note": "승인 라벨 원장. 모델 프롬프트/완성본은 src.model.build_finetune_data로 별도 변환한다.",
    }
    (out_dir / "model_review_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Finalized {len(approved)} approved labels in {out_dir.resolve()} (split: {manifest['approvedSplitCounts']})")
    if index_version and tokenizer:
        build_model_inputs(out_dir / "model_gold_v1.jsonl", out_dir, index_version, tokenizer)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("generate", help="generate the local review page")
    make.add_argument("--extra-eval", type=Path, default=DEFAULT_EXTRA_EVAL,
                      help="additional model evaluation candidates JSONL (defaults to the imported snapshot)")
    make.add_argument("--output", type=Path, default=DEFAULT_PAGE)
    finish = sub.add_parser("finalize", help="validate the human-reviewed export and write approved ledgers")
    finish.add_argument("--input", type=Path, required=True)
    finish.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    finish.add_argument("--index-version", help="also build model inputs using this retrieval index")
    finish.add_argument("--tokenizer", help="tokenizer for the 4096-token check (required with --index-version)")
    args = parser.parse_args()
    try:
        if args.command == "generate":
            generate([*DEFAULT_FILES, *([args.extra_eval] if args.extra_eval else [])], args.output)
        else:
            if bool(args.index_version) != bool(args.tokenizer):
                parser.error("모델 입력 변환에는 --index-version과 --tokenizer가 함께 필요합니다")
            finalize(args.input, args.out_dir, index_version=args.index_version, tokenizer=args.tokenizer)
    except (ValueError, FileNotFoundError) as exc:
        parser.exit(1, f"Review data error: {exc}\n")


if __name__ == "__main__":
    main()
