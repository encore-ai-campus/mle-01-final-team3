"""로컬 Chrome용 검색셋 100건 검수 페이지를 생성한다.

외부 서비스로 데이터를 전송하지 않는다. 브라우저에서 후보를 열어 필수
근거·인용·출처 위치를 확인하고 APPROVED/HOLD/REJECT를 기록한 뒤, 검수
결과 JSONL을 다운로드할 수 있다.

사용:
  python scripts/review_search_candidates_100.py \
    --input data/data_evaluation/검색_평가셋_100건_candidates.jsonl \
    --output data/data_evaluation/search_review_100.html
  start data/data_evaluation/search_review_100.html
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def resolve(value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_absolute():
        return path.resolve()
    for base in (Path.cwd(), Path(__file__).resolve().parents[1]):
        candidate = (base / path).resolve()
        if candidate.exists():
            return candidate
    return (Path.cwd() / path).resolve()


def load(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("record_type") == "search_evaluation_case" or "query" in row:
            rows.append(row)
    if not rows:
        raise ValueError(f"검색 평가 레코드가 없습니다: {path}")
    return rows


def source_links(row: dict[str, Any]) -> list[dict[str, Any]]:
    answer = row.get("answer", {})
    links = []
    for item in answer.get("source_locations", []):
        path = item.get("source_path") or item.get("pathOrUrl")
        links.append({**item, "source_path": path})
    for item in row.get("requiredEvidence", []):
        ref = item.get("sourceRef", {})
        if ref:
            links.append({**ref, "quote": item.get("quote")})
    return links


def resolve_source(root: Path, value: str | None) -> Path | None:
    if not value or str(value).startswith(("http://", "https://")):
        return None
    candidate = Path(value)
    options = [candidate] if candidate.is_absolute() else [root / candidate, Path.cwd() / candidate]
    options.append(root / "data" / "data_chunking" / candidate.name)
    for option in options:
        if option.is_file():
            return option.resolve()
    matches = list((root / "data").rglob(candidate.name)) if (root / "data").is_dir() else []
    return matches[0].resolve() if matches else None


def load_source_texts(rows: list[dict[str, Any]], root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for row in rows:
        for link in source_links(row):
            raw = link.get("source_path") or link.get("pathOrUrl")
            path = resolve_source(root, str(raw)) if raw else None
            if not path or str(path) in result:
                continue
            try:
                result[str(path)] = path.read_text(encoding="utf-8")[:2_000_000]
            except (OSError, UnicodeDecodeError):
                result[str(path)] = f"원본 파일을 읽지 못했습니다: {path}"
    return result


def find_chunk(value: Any, chunk_id: str) -> Any | None:
    """Find a chunk/record by chunk_id in JSON, JSONL-shaped or nested data."""
    if isinstance(value, dict):
        if str(value.get("chunk_id", "")) == chunk_id or str(value.get("chunkId", "")) == chunk_id:
            return value
        for child in value.values():
            found = find_chunk(child, chunk_id)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = find_chunk(child, chunk_id)
            if found is not None:
                return found
    return None


def load_source_snippets(rows: list[dict[str, Any]], root: Path) -> dict[str, str]:
    snippets: dict[str, str] = {}
    for row in rows:
        for link in source_links(row):
            raw_path = link.get("source_path") or link.get("pathOrUrl")
            chunk_id = link.get("chunk_id") or link.get("chunkId")
            if not raw_path or not chunk_id:
                continue
            # 검색 평가의 chunk 근거는 법령 원본 경로(source_path)가 아니라
            # 청킹 릴리스의 단일 원장 text_chunks.jsonl에서 찾는다.
            chunk_store = root / "data" / "data_chunking" / "text_chunks.jsonl"
            path = chunk_store if chunk_store.is_file() else resolve_source(root, str(raw_path))
            if not path:
                continue
            key = f"{path}::{chunk_id}"
            if key in snippets:
                continue
            try:
                text = path.read_text(encoding="utf-8")
                found = None
                # JSONL is common in this repository; scan line by line first.
                for line in text.splitlines():
                    if chunk_id in line:
                        try:
                            candidate = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        found = find_chunk(candidate, str(chunk_id))
                        if found is not None:
                            break
                if found is None:
                    try:
                        found = find_chunk(json.loads(text), str(chunk_id))
                    except json.JSONDecodeError:
                        found = None
                if found is None:
                    snippets[key] = "해당 chunk_id를 원본 파일에서 찾지 못했습니다.\n\n" + text[:20000]
                else:
                    snippets[key] = json.dumps(found, ensure_ascii=False, indent=2)[:200000]
            except (OSError, UnicodeDecodeError) as exc:
                snippets[key] = f"원문 추출 실패: {exc}"
    return snippets


HTML = r"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>검색셋 100건 골든셋 후보 검수</title>
<style>
body{font-family:Arial,sans-serif;background:#f5f7fb;color:#172033;margin:0}.top{position:sticky;top:0;background:#172033;color:white;padding:14px 22px;z-index:2}.top h1{margin:0 0 8px;font-size:20px}.toolbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.toolbar input,.toolbar select,.toolbar button{padding:8px;border-radius:6px;border:1px solid #cbd3e1}.toolbar button{cursor:pointer;background:white}.layout{display:grid;grid-template-columns:280px 1fr;gap:16px;padding:16px;max-width:1500px;margin:auto}.panel,.card{background:white;border:1px solid #dce2ec;border-radius:10px;padding:16px;box-shadow:0 2px 8px #1322380a}.list{max-height:calc(100vh - 150px);overflow:auto}.item{padding:10px;border-bottom:1px solid #edf0f5;cursor:pointer}.item.active{background:#e9f0ff}.badge{display:inline-block;padding:3px 7px;border-radius:999px;font-size:12px;background:#e9edf5}.approved{background:#d7f5df}.hold{background:#fff0bd}.reject{background:#ffd9d9}.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.wide{grid-column:1/-1}pre{white-space:pre-wrap;background:#f7f8fb;padding:12px;border-radius:7px;max-height:280px;overflow:auto}.quote{border-left:4px solid #5078d8;padding-left:10px}.actions{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap}.actions button{padding:10px 16px;border:0;border-radius:7px;cursor:pointer;transition:background .15s,box-shadow .15s,transform .15s}.a{background:#c9f0d1}.h{background:#ffe49a}.nav{background:#dbe5ff}.selected{box-shadow:0 0 0 3px #2459b8 inset;font-weight:bold;transform:translateY(-1px)}.nav-flash{background:#86aaf5!important;color:white;box-shadow:0 0 0 3px #2459b8 inset}.error{color:#b42318}.muted{color:#667085;font-size:13px}a{color:#2459b8;word-break:break-all}
</style></head><body><header class="top"><h1>검색셋 100건 골든셋 후보 검수</h1><div class="toolbar"><label>작성자 <input id="labeler" placeholder="작성자 이름"></label><label>검수자 <input id="reviewer" placeholder="검수자 이름"></label><input id="q" placeholder="ID·질의·근거 검색"><select id="filter"><option value="ALL">전체</option><option>DRAFT</option><option>APPROVED</option><option>HOLD</option></select><button onclick="downloadAll()">전체 검수 기록 다운로드</button><button onclick="downloadApproved()">승인본 다운로드</button><span id="count"></span></div></header><main class="layout"><aside class="panel list" id="list"></aside><section id="detail"></section></main><script>
const rows=__ROWS__; const sourceTexts=__SOURCE_TEXTS__; const sourceSnippets=__SOURCE_SNIPPETS__; const inputPath=__INPUT__;
let state=rows.map(x=>structuredClone(x)), index=0, navFlash='', sessionLabeler=localStorage.getItem('searchReview100.labeler')||'', sessionReviewer=localStorage.getItem('searchReview100.reviewer')||'';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const id=r=>r.id||r.case_id||''; const status=r=>r.reviewStatus||r.status||'DRAFT';
const evidence=r=>(r.requiredEvidence||r.required_evidence_units||r.answer?.source_locations||[]);
function filtered(){let q=document.querySelector('#q').value.toLowerCase(), f=document.querySelector('#filter').value;return state.map((r,i)=>({r,i})).filter(x=>(f==='ALL'||status(x.r)===f)&&(!q||JSON.stringify(x.r).toLowerCase().includes(q)))}
function renderList(){let xs=filtered(); document.querySelector('#count').textContent=`${xs.length}/${state.length}건`;document.querySelector('#list').innerHTML=xs.map(x=>`<div class="item ${x.i===index?'active':''}" onclick="index=${x.i};render()"><b>${esc(id(x.r))}</b> <span class="badge ${status(x.r).toLowerCase()}">${esc(status(x.r))}</span><div>${esc(x.r.query)}</div></div>`).join('')||'<p>검색 결과 없음</p>'}
function links(r){let a=[];for(const x of (r.answer?.source_locations||[])){let p=x.source_path||x.pathOrUrl||'', cid=x.chunk_id||x.chunkId||'';let key=Object.keys(sourceTexts).find(k=>k.endsWith(String(p).replaceAll('\\','/'))||k===p);let skey=Object.keys(sourceSnippets).find(k=>k.endsWith('::'+cid));let body=skey?`<details open><summary><b>해당 chunk 법문 바로 보기</b></summary><pre class="source highlight">${esc(sourceSnippets[skey])}</pre></details>`:'<span class="muted">해당 chunk 원문을 찾지 못함</span>';let full=key?`<details><summary>원본 파일 전체 보기</summary><pre class="source">${esc(sourceTexts[key])}</pre></details>`:'';a.push(`<li><b>${esc(p)}</b><br><span class="muted">chunk: ${esc(cid)} / 위치: ${esc(x.source_span||x.locator)}</span>${body}${full}</li>`)}return a.join('')||'<li class="muted">source_locations 없음</li>'}
function render(){renderList();let r=state[index];if(!r)return;let ev=evidence(r);document.querySelector('#detail').innerHTML=`<div class="card"><div class="muted">${esc(inputPath)} · ${index+1}/${state.length}</div><h2>${esc(id(r))}</h2><div class="grid"><div class="wide"><h3>검색 질의</h3><pre>${esc(r.query)}</pre></div><div><h3>질의 유형</h3><p>${esc(r.query_type||r.queryType||'')}</p><h3>그룹 / 난이도</h3><p>${esc(r.group_id||r.groupId)} / ${esc(r.difficulty)}</p></div><div><h3>광고·표현</h3><pre>${esc(r.advertisement_copy||r.advertisementText||r.violation_expression||'')}</pre></div><div class="wide"><h3>필수 정답 근거</h3>${ev.map((x,i)=>`<div class="quote"><b>${i+1}. ${esc(x.document_title||x.title||x.kind||'근거')}</b><p>${esc(x.citation||x.quote||x.legal_provision||JSON.stringify(x))}</p><div class="muted">${esc((x.relevant_chunk_ids||x.relevantChunkIds||[]).join(', '))}</div></div>`).join('')||'<p class="error">필수 근거가 없습니다.</p>'}</div><div class="wide"><h3>데이터 원문</h3><ul>${links(r)}</ul></div></div><label>검수의견 (HOLD 필수)<br><textarea id="note" style="width:100%;height:70px">${esc(r.review?.review_note||r.reviewNote||r.review_notes||'')}</textarea></label><div class="actions"><button class="a ${status(r)==='APPROVED'?'selected':''}" onclick="setStatus('APPROVED')">이 건 승인</button><button class="h ${status(r)==='HOLD'?'selected':''}" onclick="setStatus('HOLD')">보류</button><button class="nav ${navFlash==='prev'?'nav-flash':''}" onclick="move(-1)">이전</button><button class="nav ${navFlash==='next'?'nav-flash':''}" onclick="move(1)">다음</button></div><p class="muted">승인 시 APPROVED, 보류 시 HOLD로 저장됩니다. HOLD는 검수의견이 없으면 저장되지 않습니다.</p></div>`}
function setStatus(s){let r=state[index], note=document.querySelector('#note').value.trim();if(s==='HOLD'&&!note){alert('HOLD 처리하려면 검수의견을 반드시 입력해야 합니다.');document.querySelector('#note').focus();return}r.status=s;r.reviewStatus=s;r.needs_human_review=false;r.review={...(r.review||{}),review_status:s,reviewed_at:new Date().toISOString(),review_note:note};r.reviewNote=note;render()}
function move(d){index=Math.max(0,Math.min(state.length-1,index+d));navFlash=d<0?'prev':'next';render();setTimeout(()=>{navFlash='';render()},450)}
const originalRender=render;
render=function(){originalRender();let r=state[index];document.querySelector('#labeler').value=sessionLabeler||r?.labeler||r?.author||r?.review?.labeler||'';document.querySelector('#reviewer').value=sessionReviewer||r?.reviewer||r?.review?.independent_reviewer||'';if(r&&status(r)==='DRAFT')document.querySelector('#note').value=''};
const originalSetStatus=setStatus;
setStatus=function(s){let labeler=document.querySelector('#labeler').value.trim(), reviewer=document.querySelector('#reviewer').value.trim();if(!labeler||!reviewer){alert('작성자와 검수자 이름을 입력하세요.');return}sessionLabeler=labeler;sessionReviewer=reviewer;let r=state[index];r.labeler=labeler;r.reviewer=reviewer;r.review={...(r.review||{}),labeler:labeler,independent_reviewer:reviewer};originalSetStatus(s)};
function download(rows,name){let text=rows.map(r=>JSON.stringify(r)).join('\n')+'\n';let blob=new Blob([text],{type:'application/x-ndjson;charset=utf-8'}),a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=name;a.click();URL.revokeObjectURL(a.href)}
function downloadAll(){download(state,'search_candidates_100_reviewed.jsonl')}function downloadApproved(){download(state.filter(r=>status(r)==='APPROVED'),'search_candidates_100_approved.jsonl')}
document.querySelector('#labeler').oninput=()=>{sessionLabeler=document.querySelector('#labeler').value;localStorage.setItem('searchReview100.labeler',sessionLabeler)};document.querySelector('#reviewer').oninput=()=>{sessionReviewer=document.querySelector('#reviewer').value;localStorage.setItem('searchReview100.reviewer',sessionReviewer)};document.querySelector('#q').oninput=renderList;document.querySelector('#filter').onchange=renderList;render();
</script></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = resolve(args.input)
    output = resolve(args.output)
    rows = load(source)
    source_texts = load_source_texts(rows, Path(__file__).resolve().parents[1])
    source_snippets = load_source_snippets(rows, Path(__file__).resolve().parents[1])
    payload = HTML.replace("__ROWS__", json.dumps(rows, ensure_ascii=False).replace("</", "<\\/"))
    payload = payload.replace("__SOURCE_TEXTS__", json.dumps(source_texts, ensure_ascii=False).replace("</", "<\\/"))
    payload = payload.replace("__SOURCE_SNIPPETS__", json.dumps(source_snippets, ensure_ascii=False).replace("</", "<\\/"))
    payload = payload.replace("__INPUT__", json.dumps(str(source)))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(payload, encoding="utf-8")
    print(f"검수 페이지 생성: {output}")
    print(f"브라우저에서 열기: start \"\" \"{output}\"")


if __name__ == "__main__":
    main()
