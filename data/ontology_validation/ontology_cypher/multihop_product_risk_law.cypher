MATCH (p:Product)-[:ADVERTISED_AS]->(ad:Advertisement {advertisement_id:'AD-TEST-GENERAL-001'})
MATCH (ad)-[:HAS_CLAIM]->(claim:AdvertisementClaim)-[risk:INDICATES_RISK_OF]->(v:ViolationType)
MATCH (p)-[:CONTAINS]->(:ProductIngredient)-[:REFERS_TO]->(i:Ingredient)-[:HAS_CLAIM]->(fc:FunctionalClaim)-[:ALLOWS]->(phrase:AllowedPhrase)
MATCH (v)-[def:DEFINED_BY]->(provision:LegalProvision)
MATCH (provision)-[:PART_OF]->(law:LegalDocument)
MATCH (e:Evidence)-[:EVIDENCE_FROM]->(provision)
RETURN ad.advertisement_id AS 광고ID,
       p.product_id AS 제품ID,
       p.product_category AS 식품유형,
       claim.text AS 광고표현,
       i.name AS 원재료,
       fc.claim_text AS 기능성인정문구_가상,
       phrase.phrase_text AS 허용문구_가상,
       v.code AS 위험유형_테스트분류,
       risk.data_status AS 표현위험_데이터구분,
       provision.provision_id AS 법령조항ID,
       type(def) AS 법령관계,
       e.quote AS 법령원문,
       law.title AS 법령명,
       law.promulgation_no AS 공포번호,
       law.effective_from AS 시행일,
       e.source_path AS 출처파일,
       e.source_span AS 원문위치,
       e.evidence_id AS evidence_id;
