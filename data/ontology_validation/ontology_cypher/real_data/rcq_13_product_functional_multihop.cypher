// RCQ-13(실데이터) 제품의 주된 기능성 멀티홉 — 제품 → 원재료 → (규칙 매핑) 표준 원료 → 인정 기능성, 매핑 상태·출처
MATCH (p:Product)-[:CONTAINS]->(pi:ProductIngredient)-[m:REFERS_TO]->(i:Ingredient)-[h:HAS_CLAIM]->(fc:FunctionalClaim)
OPTIONAL MATCH (co:Company)-[:MANUFACTURES]->(p)
RETURN p.name AS 제품, co.name AS 업체, pi.name AS 원재료표기, i.name AS 표준원료, i.official_id AS 인정번호,
       fc.text AS 인정기능성, m.status AS 매핑상태, h.source_chunk_id AS 기능성출처
ORDER BY 제품, 표준원료
