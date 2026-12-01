// RCQ-11(실데이터) 처분 멀티홉 — 업체 ← 처분 → 근거 조항 → 법령(시행일), 처분 원문 청크
MATCH (co:Company)<-[:ISSUED_FOR]-(ea:EnforcementAction)-[g:GROUNDED_IN]->(p:LegalProvision)-[:PART_OF]->(ld:LegalDocument)
OPTIONAL MATCH (lp_chunk:Chunk {chunk_id: p.provision_id})
RETURN co.name AS 업체, ea.name AS 처분, p.provision_id AS 근거조항, lp_chunk.law_name AS 법령명,
       lp_chunk.effective_from AS 시행일, g.source_chunk_id AS 처분원문청크
ORDER BY 업체
