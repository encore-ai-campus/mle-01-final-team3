MATCH (ad:Advertisement {advertisement_id:'AD-TEST-HFF-001'})-[:HAS_CLAIM]->(c:AdvertisementClaim)
     MATCH (:Product {product_category:'HEALTH_FUNCTIONAL_FOOD'})-[:CONTAINS]->(:ProductIngredient)-[:REFERS_TO]->(:Ingredient)-[:HAS_CLAIM]->(:FunctionalClaim)-[:ALLOWS]->(ap:AllowedPhrase)
     OPTIONAL MATCH (c)-[:INDICATES_RISK_OF]->(v:ViolationType)
     RETURN c.text AS 광고표현, ap.phrase_text AS 허용문구, c.text=ap.phrase_text AS 완전일치,
            v.code AS 테스트위험코드, c.data_status AS 데이터구분
