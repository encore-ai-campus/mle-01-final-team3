MATCH (p:Product {product_category:'HEALTH_FUNCTIONAL_FOOD'})-[:CONTAINS]->(:ProductIngredient)-[:REFERS_TO]->(i:Ingredient)-[:HAS_CLAIM]->(fc:FunctionalClaim)
     RETURN p.product_id AS 제품ID, i.name AS 원재료, fc.claim_text AS 기능성, i.data_status AS 데이터구분
