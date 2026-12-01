// CQ-02(실데이터) 질병 예방·치료 표현 — 별표1 1호(질병 예방·치료 오인) 계열로 분류된 표현과 처분
MATCH (src)-[:CONTAINS_EXPRESSION]->(c:AdvertisementClaim)-[:INDICATES_RISK_OF]->(v:ViolationType)
WHERE v.code STARTS WITH '1-' OR v.code = '법8-1-1'
RETURN labels(src)[0] AS 출처유형, coalesce(src.name, src.entity_id) AS 처분_사례, c.text AS 표현, v.code AS 위반코드
