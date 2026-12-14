// CQ-05b(실데이터) 원료의 인정 기능성 — Ingredient → FunctionalClaim
// 인정 기능성만 본다: 사례집 광고 문구·지침 예시에서 모델이 뽑은 CANDIDATE 관계는 제외(검수 2026-12-14)
MATCH (i:Ingredient)-[r:HAS_CLAIM]->(fc:FunctionalClaim)
WHERE r.status = 'CONFIRMED'
RETURN i.name AS 원료, i.official_id AS 인정번호, fc.text AS 기능성, r.source_chunk_id AS 출처청크
ORDER BY 원료
