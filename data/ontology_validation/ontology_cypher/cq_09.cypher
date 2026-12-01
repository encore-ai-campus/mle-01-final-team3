MATCH (d:ReviewDecision {decision_id:'DEC-TEST-HFF-001', result:'UNSUITABLE'})-[:ANALYZES]->(c:AdvertisementClaim)
     MATCH (:Product {product_category:'HEALTH_FUNCTIONAL_FOOD'})-[:CONTAINS]->(:ProductIngredient)-[:REFERS_TO]->(:Ingredient)-[:HAS_CLAIM]->(:FunctionalClaim)-[:ALLOWS]->(ap:AllowedPhrase)
     OPTIONAL MATCH (d)-[:GENERATES_TASK]->(t:FollowUpTask)
     RETURN d.decision_id AS 판단ID, c.text AS 기존표현, ap.phrase_text AS 대안문구,
            t.task_type AS 후속업무, t.status AS 업무상태, d.data_status AS 데이터구분
