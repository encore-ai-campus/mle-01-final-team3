// CQ-03/04(실데이터) 광고 표현과 인정 기능성 문구 비교 — 광고 표현 문자열이 인정 기능성 문구에 들어 있는가
MATCH (c:AdvertisementClaim) WHERE size(c.text) >= 2
MATCH (i:Ingredient)-[:HAS_CLAIM]->(fc:FunctionalClaim)
WHERE fc.text CONTAINS c.text
RETURN c.text AS 광고표현, i.name AS 인정원료, fc.text AS 인정기능성, fc.source_chunk_id AS 인정출처
ORDER BY 광고표현
