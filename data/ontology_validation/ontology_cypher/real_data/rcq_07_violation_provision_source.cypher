// CQ-07(실데이터) 위반 유형의 법령 조항과 원문 출처 — ViolationType → LegalProvision → LegalDocument, 근거 원문·시행일
MATCH (v:ViolationType)-[:DEFINED_BY]->(p:LegalProvision)
OPTIONAL MATCH (p)-[:PART_OF]->(ld:LegalDocument)
OPTIONAL MATCH (ch:Chunk {chunk_id: p.provision_id})
RETURN v.code AS 위반코드, p.provision_id AS 조항ID, coalesce(ld.name, ld.title, ch.law_name) AS 법령명,
       coalesce(ch.notice_no, ld.promulgation_no) AS 번호,
       coalesce(ch.effective_from, ld.effective_from) AS 시행일, ch.effective_from_basis AS 시행일근거
ORDER BY 위반코드
