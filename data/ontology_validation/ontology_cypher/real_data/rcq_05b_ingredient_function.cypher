// CQ-05b(실데이터) 원료의 인정 기능성 — Ingredient → FunctionalClaim
MATCH (i:Ingredient)-[r:HAS_CLAIM]->(fc:FunctionalClaim)
RETURN i.name AS 원료, i.official_id AS 인정번호, fc.text AS 기능성, r.source_chunk_id AS 출처청크
ORDER BY 원료
