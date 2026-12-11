import type { EvidenceHierarchy } from "../../api/reviewFlowTypes";

const labels = { DOCUMENT: "문서", ARTICLE: "조", PARAGRAPH: "항", ITEM: "호", SUBITEM: "목", APPENDIX: "별표", CHUNK: "청크" };

export function EvidenceHierarchyPanel({ hierarchy }: { hierarchy?: EvidenceHierarchy | null }) {
  if (!hierarchy) return null;
  return <section className="evidence-hierarchy" aria-label="법령 소속 계층">
    <h4>법령 소속 계층</h4>
    <p>원문에 기록된 문서·상위 조항의 소속 정보입니다.</p>
    {!hierarchy.complete ? <p className="field__hint">일부 상위 노드를 확인하지 못했습니다.</p> : null}
    <ol aria-label="문서와 상위 조항">
      {hierarchy.nodes.map((node) => <li key={node.id}>
        <strong>{labels[node.nodeType]}</strong> <span>{node.label}</span>
        <small className="retrieval-path-id">{node.id}</small>
        {node.parentId ? <small className="retrieval-path-id">상위 노드: {node.parentId}</small> : null}
        <dl className="hierarchy-position">
          {(["article", "paragraph", "item", "subitem"] as const).filter((key) => node[key] != null).map((key) =>
            <div key={key}><dt>{{ article: "조", paragraph: "항", item: "호", subitem: "목" }[key]}</dt><dd>{node[key]}</dd></div>)}
        </dl>
        {node.sourceSpan ? <small>원문 위치: {node.sourceSpan}</small> : null}
        {node.sourcePage != null ? <small> · 페이지: {node.sourcePage}</small> : null}
        {node.documentVersion ? <small> · 버전: {node.documentVersion}</small> : null}
      </li>)}
    </ol>
    {hierarchy.edges.length > 0 ? <details><summary>소속 관계의 ID와 방향</summary>
      <ul>{hierarchy.edges.map((edge) => <li key={`${edge.fromId}-${edge.toId}`}>
        <code>{edge.fromId} → {edge.toId}</code>
        <span> · {edge.type} · 자식에서 상위 노드로 · 원문 청크 메타데이터</span>
      </li>)}</ul>
    </details> : null}
  </section>;
}
