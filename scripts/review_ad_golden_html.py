"""광고문구 골든셋 검수 화면(HTML 한 파일)을 만든다.

외부로 데이터를 보내지 않는다. 브라우저에서 한 건씩 보며 승인/보류/반려를
누르면 브라우저에 자동 저장되고, 끝나면 결과 JSONL을 내려받는다.

사용:
  python scripts/review_ad_golden_html.py \
    --input data/data_evaluation/광고문구_검색골든셋_추가초안_AG0061-0080.jsonl
  start data/data_evaluation/광고문구_골든셋_검수_AG0061-0080.html
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>__TITLE__</title><style>
body{font:15px/1.55 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#17212b}
.top{position:sticky;top:0;z-index:2;background:#111c34;color:#fff;padding:12px 20px;display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.top input{width:120px;padding:5px;border-radius:4px;border:0}
.layout{display:grid;grid-template-columns:260px minmax(0,1fr);gap:16px;max-width:1500px;margin:16px auto;padding:0 16px}
.panel{background:#fff;border:1px solid #d5dce2;border-radius:10px;padding:14px}
.list div{padding:6px 8px;border-radius:5px;cursor:pointer;font-size:13px;display:flex;justify-content:space-between;gap:6px}
.list div.on{background:#dfe9fb;font-weight:700}
.badge{font-size:11px;padding:1px 6px;border-radius:9px;background:#e5e7eb;white-space:nowrap}
.APPROVED{background:#c8f0d2}.HOLD{background:#ffe8a8}.REJECTED{background:#f8c9c9}
.copy{font-size:22px;font-weight:700;background:#fffbe8;border-left:5px solid #e0a800;padding:12px 14px;margin:8px 0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:900px){.grid,.layout{grid-template-columns:1fr}}
.card{border-left:4px solid #4c74d9;background:#fafbfe;padding:8px 12px}.card h3{margin:0 0 4px;font-size:14px;color:#334}
.chunk{border:1px solid #d5dce2;border-radius:6px;padding:8px;margin:6px 0;background:#fff}
.chunk .id{font:12px Consolas,monospace;color:#52616e}.chunk pre{white-space:pre-wrap;margin:4px 0 0;font:13px/1.45 system-ui}
.rel{border-left:4px solid #198754}.alw{border-left:4px solid #9aa5b1}
button{font:inherit;padding:8px 14px;margin:3px;border:1px solid #708090;border-radius:6px;background:#fff;cursor:pointer}
button.a{background:#198754;color:#fff;border:0}button.h{background:#e0a800;border:0}button.r{background:#c0392b;color:#fff;border:0}
textarea{width:100%;box-sizing:border-box;font:inherit;padding:8px;border:1px solid #9eabb7;border-radius:5px}
.muted{color:#52616e;font-size:13px}.guide{font-size:13px;background:#eef3ff;border-radius:6px;padding:8px 12px}
</style></head><body>
<div class="top"><b>__TITLE__</b>
<label>검수자 <input id="reviewer" placeholder="이름 입력"></label>
<span id="count"></span>
<button onclick="download(false)">전체 결과 받기</button>
<button onclick="download(true)">승인본만 받기</button>
<button onclick="resetAll()" title="브라우저에 저장된 검수 기록을 지우고 처음 상태로">기록 초기화</button></div>
<div class="layout"><div class="panel list" id="list"></div><div class="panel" id="detail"></div></div>
<script>
const ORIGINAL=__ROWS__, KEY='adGoldenReview:__KEY__';
const mem={};let canStore=true;try{localStorage.setItem('__t','1');localStorage.removeItem('__t')}catch(e){canStore=false}
const store={get:k=>canStore?localStorage.getItem(k):(mem[k]??null),set:(k,v)=>canStore?localStorage.setItem(k,v):(mem[k]=v),del:k=>canStore?localStorage.removeItem(k):delete mem[k]};
const saved=JSON.parse(store.get(KEY)||'null')||[], sig=r=>JSON.stringify([r.advertisement_copy,r.violation_type_code,r.additional_violation_codes,r.product_facts,r.answer&&r.answer.relevant_chunk_ids,r.answer&&r.answer.reference_chunk_ids]);
// 파일 내용이 우선이고, 내용이 그대로인 건만 브라우저에 저장된 검수 기록을 이어 붙인다.
let rows=ORIGINAL.map(o=>{const s=saved.find(x=>x.case_id===o.case_id);const r=structuredClone(o);if(s&&sig(s)===sig(o))r.review=s.review;return r}), idx=0;
const rv=document.querySelector('#reviewer'); rv.value=store.get('adGoldenReview.reviewer')||'';
rv.oninput=()=>store.set('adGoldenReview.reviewer',rv.value.trim());
if(!canStore)document.querySelector('#count').insertAdjacentHTML('afterend','<b style="color:#ffd24d">자동 저장 안 됨: 창을 닫기 전에 결과를 꼭 받으세요</b>');
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const save=()=>store.set(KEY,JSON.stringify(rows));
const st=r=>(r.review&&r.review.status)||'PENDING';
const LABEL={PENDING:'대기',APPROVED:'승인',HOLD:'보류',REJECTED:'반려'};
function kst(){const d=new Date(Date.now()+9*3600e3);return d.toISOString().slice(0,19)+'+09:00'}
function chunks(ids,texts,cls){const m={};(texts||[]).forEach(t=>m[t.chunk_id]=t.text);
 return (ids||[]).map(i=>`<div class="chunk ${cls}"><div class="id">${esc(i)}</div><pre>${esc((m[i]||'(본문 없음)').replace(/\s{2,}/g,' ').slice(0,600))}</pre></div>`).join('')||'<p class="muted">없음</p>'}
function renderList(){const c={};rows.forEach(r=>c[st(r)]=(c[st(r)]||0)+1);
 document.querySelector('#count').textContent=`총 ${rows.length}건 · 승인 ${c.APPROVED||0} · 보류 ${c.HOLD||0} · 반려 ${c.REJECTED||0} · 대기 ${c.PENDING||0}`;
 document.querySelector('#list').innerHTML=rows.map((r,i)=>`<div class="${i===idx?'on':''}" onclick="go(${i})"><span>${esc(r.case_id)} · ${esc(r.violation_type_code||'정상')}</span><span class="badge ${st(r)}">${LABEL[st(r)]}</span></div>`).join('')}
function render(){renderList();const r=rows[idx],a=r.answer||{},rev=r.review||{};
 document.querySelector('#detail').innerHTML=`
 <div class="muted">${idx+1} / ${rows.length} · 작성자 ${esc(r.author)} · 현재 상태 <span class="badge ${st(r)}">${LABEL[st(r)]}</span></div>
 <h2 style="margin:4px 0">${esc(r.case_id)}</h2>
 <div class="copy">${esc(r.advertisement_copy)}</div>
 <div class="grid">
  <div class="card"><h3>판정</h3>${r.is_violation?'위반':'적합(위반 아님)'} · 대표 코드 <b>${esc(r.violation_type_code||'-')}</b> · 추가 코드 ${esc((r.additional_violation_codes||[]).join(', ')||'없음')}<br>
   <span class="muted">표현 방식 ${esc(r.expression_style)} · 제품 분류 ${esc(r.product_category)}</span></div>
  <div class="card"><h3>판정 이유</h3>${esc(r.rationale)}</div>
  <div class="card"><h3>제품 정보</h3><pre style="white-space:pre-wrap;margin:0;font:13px system-ui">${esc(JSON.stringify(r.product_facts,null,1).replace(/[{}"]/g,'').trim())}</pre></div>
  <div class="card guide"><b>확인할 것</b><br>${r.is_violation?'':'정상 광고: 어떤 위반 코드에도 걸리지 않나요? 허용 근거 범위를 벗어나는 말(효과 단정, 질병, 다른 기능)이 섞여 있지 않나요?<br>'}1. 문구만 보고 이 코드가 떠오르나요? (법령 낱말이 문구에 그대로 있으면 안 돼요)<br>2. 더 무거운 위반 코드가 있으면 그게 대표 코드여야 해요.<br>3. 정답 조각이 대표 코드의 조항·별표 행과 맞나요?</div>
 </div>
 ${r.is_violation?`<h3>정답 조각 (대표 코드)</h3>${chunks(a.relevant_chunk_ids,a.relevant_chunk_texts,'rel')}`:'<h3>정답 조각</h3><p class="muted">정상 광고라 정답 조각이 없어요. 허용 조각에 허용 근거(예외 조항·고시 기능성 문구)가 있으면 함께 보세요.</p>'}
 <details><summary class="muted">허용 조각 ${(a.allowed_answer_chunk_ids||[]).length}개 보기</summary>${chunks(a.allowed_answer_chunk_ids,a.allowed_answer_chunk_texts,'alw')}</details>
 ${(a.reference_chunk_ids||[]).length?`<h3>참고 조각 (인용 조항 · 점수에 안 들어가는 별도 지표)</h3><p class="muted">별표 행이 "제2조 각 호"를 가리킬 때, 문구가 다루는 사항(원재료·성분·내용량은 제1호, 소비기한·산란일은 제2호)과 맞는 호인지 봐 주세요.</p>${chunks(a.reference_chunk_ids,a.reference_chunk_texts,'alw')}`:''}
 <h3>검수 메모</h3><textarea id="note" rows="2" placeholder="보류·반려할 때는 이유를 꼭 적어 주세요">${esc(rev.note||'')}</textarea>
 <div><button class="a" onclick="set('APPROVED')">승인</button><button class="h" onclick="set('HOLD')">보류</button><button class="r" onclick="set('REJECTED')">반려</button>
 <button onclick="go(idx-1)">이전</button><button onclick="go(idx+1)">다음</button></div>
 <p class="muted">단축키: A 승인 · H 보류 · R 반려 · ←/→ 이동 (메모 칸 밖에서). 누르면 브라우저에 바로 저장돼요.</p>`}
function go(i){if(i>=0&&i<rows.length){idx=i;render()}}
function set(s){const name=rv.value.trim();if(!name){alert('위쪽에 검수자 이름을 먼저 적어 주세요.');rv.focus();return}
 const r=rows[idx];if(name===r.author){alert('작성자와 검수자가 같아요. 다른 사람이 검수해야 해요.');return}
 const note=document.querySelector('#note').value.trim();
 if(s!=='APPROVED'&&!note){alert('보류·반려는 이유를 메모에 적어야 해요.');document.querySelector('#note').focus();return}
 r.review={reviewer:name,status:s,reviewed_at:kst(),note:note,hold_reason:s==='HOLD'?note:null};
 save();if(idx<rows.length-1)idx++;render()}
function download(approvedOnly){const out=approvedOnly?rows.filter(r=>st(r)==='APPROVED'):rows;
 if(!approvedOnly&&rows.some(r=>st(r)==='PENDING')&&!confirm('아직 대기 중인 건이 있어요. 그래도 받을까요?'))return;
 const blob=new Blob([out.map(r=>JSON.stringify(r)).join('\n')+'\n'],{type:'application/json'});
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='__KEY__'+(approvedOnly?'_승인본':'_검수결과')+'.jsonl';a.click()}
function resetAll(){if(confirm('이 화면의 검수 기록을 모두 지우고 처음 상태로 돌릴까요?')){store.del(KEY);rows=structuredClone(ORIGINAL);idx=0;render()}}
document.addEventListener('keydown',e=>{if(e.target.tagName==='TEXTAREA'||e.target.tagName==='INPUT')return;
 if(e.key==='ArrowRight')go(idx+1);else if(e.key==='ArrowLeft')go(idx-1);
 else if(e.key==='a'||e.key==='A')set('APPROVED');else if(e.key==='h'||e.key==='H')set('HOLD');else if(e.key==='r'||e.key==='R')set('REJECTED')});
render();
</script></body></html>"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True, help="검수할 광고문구 골든셋 JSONL")
    parser.add_argument("--output", help="만들 HTML 경로 (기본: 입력 파일 옆 광고문구_골든셋_검수_<범위>.html)")
    args = parser.parse_args()

    src = Path(args.input)
    if not src.is_absolute():
        src = (Path.cwd() / src) if (Path.cwd() / src).exists() else ROOT / src
    rows = [json.loads(line) for line in src.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r.get("record_type") == "search_evaluation_case"]
    if not rows:
        raise SystemExit(f"검수할 레코드가 없습니다: {src}")

    key = f"{rows[0]['case_id']}-{rows[-1]['case_id'].split('-')[-1]}".replace("-", "", 1)
    out = Path(args.output) if args.output else src.parent / f"광고문구_골든셋_검수_{key}.html"
    title = f"광고문구 골든셋 검수 ({rows[0]['case_id']}~{rows[-1]['case_id']}, {len(rows)}건)"
    data = json.dumps(rows, ensure_ascii=False).replace("</", "<\\/")
    html = PAGE.replace("__TITLE__", title).replace("__KEY__", key).replace("__ROWS__", data)
    out.write_text(html, encoding="utf-8")
    print(f"{len(rows)}건 → {out}")


if __name__ == "__main__":
    main()
