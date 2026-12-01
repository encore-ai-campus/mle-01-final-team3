// CQ-01(실데이터) 광고 표현에 적용되는 위반 유형 — 처분·사례 원문의 표현과 위반 유형, 근거 원문
MATCH (c:AdvertisementClaim)-[r:INDICATES_RISK_OF]->(v:ViolationType)
OPTIONAL MATCH (ev:Evidence {evidence_id: r.evidence_id})-[:CITES]->(ch:Chunk)
RETURN c.text AS 표현, v.code AS 위반코드, r.status AS 상태, r.source_chunk_id AS 출처청크, ev.quote AS 근거인용
ORDER BY 위반코드, 표현
