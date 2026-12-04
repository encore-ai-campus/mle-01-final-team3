// RCQ-14(실데이터) 사례·처분의 위반 분류 근거 — Case·EnforcementAction → ViolationType → LegalProvision → LegalDocument, 근거 인용
MATCH (src)-[r:CLASSIFIED_AS]->(v:ViolationType)
WHERE src:Case OR src:EnforcementAction
OPTIONAL MATCH (v)-[:DEFINED_BY]->(p:LegalProvision)
OPTIONAL MATCH (p)-[:PART_OF]->(ld:LegalDocument)
OPTIONAL MATCH (ev:Evidence {evidence_id: r.evidence_id})
RETURN labels(src)[0] AS 출처유형, coalesce(src.name, src.title, src.entity_id) AS 사례_처분, v.code AS 위반코드,
       p.provision_id AS 근거조항, coalesce(ld.name, ld.title) AS 법령명,
       left(ev.quote, 80) AS 근거인용
ORDER BY 위반코드
