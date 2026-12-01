MATCH (p:Product {product_category:'GENERAL_FOOD'})-[:ADVERTISED_AS]->(ad:Advertisement)
     MATCH (ad)-[:HAS_CLAIM]->(c:AdvertisementClaim)-[r:INDICATES_RISK_OF]->(v:ViolationType {code:'1-가'})
     RETURN p.product_id AS 제품ID, p.legal_product_type AS 식품유형, c.text AS 표현,
            v.code AS 위험유형, r.data_status AS 데이터구분
