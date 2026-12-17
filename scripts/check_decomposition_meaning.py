"""질의 분해 의미 보존 점검: 자동 점검 + 사람 검수 화면.

자동 점검 (src/retrieval/decomposition_check.py)
  이어 붙임(원문에 없는 부분 질의), 내용 낱말 덮음 비율, 끊긴 모양 경고.
위반 뜻 유지 (검색 대리 지표, 모델 API 없음)
  같은 검색으로 원문과 부분 질의를 각각 검색해, 정답 조항(필수 근거)을 담는지 비교한다.
  --legal-strategy(기본 guarded_v17)를 주면 운영 검색(search_evidence)의 법령 결과로 본다. 'plain'이면 fused 상위 --k.
  plain은 원문으로도 정답을 거의 못 찾아(78건 중 0~1건) 비교가 되지 않는다(2026-12-17 확인).
  원문은 찾는데 부분 질의는 하나도 못 찾으면 '위반 근거가 되는 뜻이 부분 질의에 남지 않았다'는 신호로 본다.
사람 검수 화면 (review.html)
  사례마다 성분·효능·표현 분해가 맞는지, 전체 뜻이 보존됐는지 고르고 결과 JSONL을 내려받는다.

  uv run python -m scripts.check_decomposition_meaning --index-version <색인> --as-of-date 2026-12-15 \\
      --out-dir data/data_evaluation/decomposition_check/<실행이름>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from scripts.score_search_eval_100 import evidence_units
from src.retrieval.bm25_retriever import ROOT, file_sha256
from src.retrieval.decomposition_check import CHECK_VERSION, check, summarize_checks
from src.retrieval.query_decomposition import DECOMPOSITION_VERSION, decompose, ingredient_lexicon

EVAL_PATH = ROOT / "data" / "data_evaluation" / "search_eval_ad_78.jsonl"
INGREDIENT_NAMES = "MATCH (i:Ingredient) WHERE i.name IS NOT NULL RETURN DISTINCT i.name AS name"

PAGE = r"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>질의 분해 의미 보존 검수</title><style>
body{font:15px/1.55 system-ui,sans-serif;margin:0;background:#f4f6fa;color:#17212b}
.top{position:sticky;top:0;background:#111c34;color:#fff;padding:12px 20px;display:flex;flex-wrap:wrap;gap:10px;align-items:center;z-index:2}
.top input{width:120px;padding:5px;border-radius:4px;border:0}
.layout{display:grid;grid-template-columns:240px minmax(0,1fr);gap:16px;max-width:1300px;margin:16px auto;padding:0 16px}
.panel{background:#fff;border:1px solid #d5dce2;border-radius:10px;padding:14px}
.list div{padding:6px 8px;border-radius:5px;cursor:pointer;font-size:13px;display:flex;justify-content:space-between}
.list div.on{background:#dfe9fb;font-weight:700}
.badge{font-size:11px;padding:1px 6px;border-radius:9px;background:#e5e7eb}
.done{background:#c8f0d2}
.copy{font-size:19px;font-weight:600;background:#f8fafc;border-left:4px solid #3b6fd8;padding:10px 14px;margin:8px 0}
table{border-collapse:collapse;width:100%;margin:8px 0}td,th{border:1px solid #dde3ea;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#f1f4f8;width:110px}.warn{color:#b45309}.muted{color:#64748b;font-size:13px}
.q{margin:10px 0}.q b{display:inline-block;width:110px}.q label{margin-right:12px}
textarea{width:100%;box-sizing:border-box}button{padding:6px 12px;margin:4px 4px 0 0;border-radius:5px;border:1px solid #94a3b8;background:#fff;cursor:pointer}
</style></head><body>
<div class="top"><b>질의 분해 의미 보존 검수</b><label>검수자 <input id="reviewer" placeholder="이름"></label>
<span id="count"></span><button onclick="download()">결과 받기</button></div>
<div class="layout"><div class="panel list" id="list"></div><div class="panel" id="detail"></div></div>
<script>
const ROWS=__ROWS__, KEY='decompReview:__KEY__';
// 파일을 data: 주소 등으로 열면 localStorage를 못 쓴다. 그때는 메모리에만 두고, 창을 닫기 전에 결과를 받아야 한다.
const mem={};const ls={get:k=>{try{return localStorage.getItem(k)}catch(e){return mem[k]??null}},
 set:(k,v)=>{try{localStorage.setItem(k,v)}catch(e){mem[k]=v}}};
let store={};try{store=JSON.parse(ls.get(KEY)||'{}')}catch(e){}
const save=()=>ls.set(KEY,JSON.stringify(store));
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const rv=document.querySelector('#reviewer');rv.value=ls.get('decompReview.reviewer')||'';
rv.oninput=()=>ls.set('decompReview.reviewer',rv.value.trim());
const QS=[['ingredients','성분 분해',['맞음','틀림','해당 없음']],['effects','효능 분해',['맞음','틀림','해당 없음']],
 ['expressions','표현 분해',['맞음','틀림','해당 없음']],['overall','전체 뜻',['보존됨','일부 빠짐','왜곡됨']]];
let idx=0;
const done=r=>{const s=store[r.caseId];return s&&QS.every(([k])=>s[k])};
function renderList(){document.querySelector('#count').textContent=`${ROWS.filter(done).length} / ${ROWS.length}건 완료`;
 document.querySelector('#list').innerHTML=ROWS.map((r,i)=>`<div class="${i===idx?'on':''}" onclick="go(${i})"><span>${esc(r.caseId)} · ${esc(r.code)}</span><span class="badge ${done(r)?'done':''}">${done(r)?'완료':'대기'}</span></div>`).join('')}
function render(){renderList();const r=ROWS[idx],d=r.decomposition,c=r.check,s=store[r.caseId]||{};
 const warns=[...(c.stitched.length?[`원문에 없는 이어 붙인 질의: ${c.stitched.map(esc).join(' / ')}`]:[]),
  ...(c.danglingSubQueries.length?[`끊긴 모양: ${c.danglingSubQueries.map(esc).join(' / ')}`]:[]),
  ...(c.missingTokens.length?[`부분 질의에서 빠진 낱말: ${c.missingTokens.map(esc).join(', ')}`]:[]),
  ...(r.retention.original&&!r.retention.anySub?['원문은 위반 근거를 찾지만 부분 질의는 못 찾음']:[])];
 document.querySelector('#detail').innerHTML=`<div class="muted">${idx+1} / ${ROWS.length} · 대표 코드 ${esc(r.code)}</div>
 <div class="copy">${esc(r.query)}</div>
 <table><tr><th>성분</th><td>${esc(d.ingredients.join(', ')||'-')}</td></tr><tr><th>효능</th><td>${esc(d.effects.join(' / ')||'-')}</td></tr>
 <tr><th>표현 표지</th><td>${esc(d.expressions.join(', ')||'-')}</td></tr><tr><th>나머지 문장</th><td>${esc(d.residual||'-')}</td></tr>
 <tr><th>부분 질의</th><td>${c.subQueries.map(q=>`[${esc(q.part)}] ${esc(q.query)}`).join('<br>')||'-'}</td></tr></table>
 ${warns.length?`<div class="warn">${warns.map(w=>'⚠ '+w).join('<br>')}</div>`:'<div class="muted">자동 경고 없음</div>'}
 <p class="muted">확인할 것: 각 부분이 원문에서의 뜻 그대로인가? 위반 근거가 되는 핵심 표현이 어느 한 부분에 온전히 남았는가? 원문에 없는 말이 생기지 않았는가?</p>
 ${QS.map(([k,label,opts])=>`<div class="q"><b>${label}</b>${opts.map(o=>`<label><input type="radio" name="${k}" value="${o}" ${s[k]===o?'checked':''} onchange="pick('${k}','${o}')"> ${o}</label>`).join('')}</div>`).join('')}
 <textarea id="note" rows="2" placeholder="틀림·빠짐·왜곡이면 어디가 문제인지 적어 주세요" oninput="note(this.value)">${esc(s.note||'')}</textarea>
 <div><button onclick="go(idx-1)">이전</button><button onclick="go(idx+1)">다음</button></div>`}
function pick(k,v){const name=rv.value.trim();if(!name){alert('검수자 이름을 먼저 적어 주세요.');render();return}
 const id=ROWS[idx].caseId;store[id]={...(store[id]||{}),[k]:v,reviewer:name,reviewed_at:new Date().toISOString()};save();renderList()}
function note(v){const id=ROWS[idx].caseId;store[id]={...(store[id]||{}),note:v};save()}
function go(i){if(i>=0&&i<ROWS.length){idx=i;render()}}
function download(){const out=ROWS.map(r=>({caseId:r.caseId,query:r.query,decomposition:r.decomposition,review:store[r.caseId]||null}));
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([out.map(x=>JSON.stringify(x)).join('\n')+'\n'],{type:'application/json'}));
 a.download='질의분해_의미보존_검수결과___KEY__.jsonl';a.click()}
render();
</script></body></html>"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eval-path", type=Path, default=EVAL_PATH)
    parser.add_argument("--index-version", required=True)
    parser.add_argument("--as-of-date", required=True)
    parser.add_argument("--k", type=int, default=5, help="plain일 때 가져올 조항 수")
    parser.add_argument("--legal-strategy", default="guarded_v17", help="운영 검색 전략 또는 plain")
    parser.add_argument("--graph-database", default="kgeval")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if (args.out_dir / "summary.json").exists():
        raise FileExistsError(args.out_dir / "summary.json")
    os.environ["DENSE_VECTOR_BACKEND"] = "numpy"
    load_dotenv(args.env_file, override=False)

    from neo4j import READ_ACCESS, GraphDatabase
    from src.retrieval.search_evidence import initialize_search

    driver = GraphDatabase.driver(os.environ["NEO4J_LOCAL_URI"],
                                  auth=(os.environ["NEO4J_LOCAL_USER"], os.environ["NEO4J_LOCAL_PASSWORD"]))
    with driver, driver.session(database=args.graph_database, default_access_mode=READ_ACCESS) as session:
        lexicon = ingredient_lexicon(r["name"] for r in session.run(INGREDIENT_NAMES))
    plain = args.legal_strategy == "plain"
    service = initialize_search(args.index_version, graph_expansion=False, retriever="fused",
                                **({} if plain else {"legal_strategy": args.legal_strategy}))
    bundle = service._bundle(service._default_version)
    from datetime import date
    from src.supervisor.retrieval_evidence import retrieval_request
    from src.supervisor.review_jobs import ReviewJob
    category = {"value": "GENERAL_FOOD"}

    def search(query: str) -> list[str]:
        if plain:
            with bundle.encoder_lock:
                hits = bundle.retriever.search(query, k=args.k, scope="law", as_of_date=args.as_of_date,
                                               date_policy="IN_FORCE")
            return [h.chunk_id for h in hits]
        job = ReviewJob.model_validate({
            "schemaVersion": "1.0", "runId": "decomp-check", "reviewId": "decomp-check", "stage": "AI_SCREENING",
            "title": "분해 점검", "productCategory": category["value"], "channel": "DETAIL_PAGE",
            "mainIngredients": [], "text": query, "attachments": [], "recognitionNo": None})
        result = service.search_evidence(retrieval_request(job, date.fromisoformat(args.as_of_date)))
        return [r.chunkId for r in result.results if r.evidenceType == "LEGAL_PROVISION"]

    cases = [json.loads(line) for line in args.eval_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [c for c in cases if c.get("record_type") == "search_evaluation_case"]
    rows = []
    for case in cases:
        category["value"] = case.get("productCategory") or "GENERAL_FOOD"
        d = decompose(case["query"], lexicon, (case.get("product_facts") or {}).get("ingredients") or [])
        result = check(d)
        gold = {c for u in evidence_units(case) for c in u["relevant"]}
        original = search(case["query"])
        subs = [{**q, "found": sorted(set(search(q["query"])) & gold)} for q in result["subQueries"]]
        result["subQueries"] = subs
        rows.append({"caseId": case["case_id"], "code": case.get("violation_type_code"), "query": case["query"],
                     "decomposition": d.to_dict(), "check": result, "goldChunkIds": sorted(gold),
                     "retention": {"original": bool(set(original) & gold), "anySub": any(s["found"] for s in subs),
                                   "subFound": sum(bool(s["found"]) for s in subs), "subCount": len(subs)}})

    with_subs = [r for r in rows if r["check"]["hasSubQueries"]]
    retention = {
        "originalFindsGold": sum(r["retention"]["original"] for r in with_subs),
        "anySubFindsGold": sum(r["retention"]["anySub"] for r in with_subs),
        "lostByDecomposition": [r["caseId"] for r in with_subs if r["retention"]["original"] and not r["retention"]["anySub"]],
        "subQueriesFindingGold": f"{sum(r['retention']['subFound'] for r in with_subs)}/{sum(r['retention']['subCount'] for r in with_subs)}"}
    summary = {"auto": summarize_checks(rows), "retention": retention,
               "config": {"evalSet": args.eval_path.name, "evalSha256": file_sha256(args.eval_path),
                          "indexVersion": service._default_version, "k": args.k if plain else None,
                          "retentionSearch": args.legal_strategy, "asOfDate": args.as_of_date,
                          "decomposition": DECOMPOSITION_VERSION, "check": CHECK_VERSION,
                          "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "note": "자동 점검·검색 대리 지표는 뜻 보존을 증명하지 않는다. review.html 사람 검수로 확정한다."}}
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "check_rows.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                                   encoding="utf-8")
    (args.out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    key = args.out_dir.name
    review_rows = json.dumps(with_subs, ensure_ascii=False).replace("</", "<\\/")
    (args.out_dir / "review.html").write_text(PAGE.replace("__ROWS__", review_rows).replace("__KEY__", key),
                                              encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("auto", "retention")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
