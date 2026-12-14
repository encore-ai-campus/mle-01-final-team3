// CQ-05(실데이터) 제품의 원재료와 제조 업체 — Product → ProductIngredient, Company → Product
MATCH (p:Product)-[:CONTAINS]->(pi:ProductIngredient)
WITH p, pi ORDER BY p.product_id, pi.name, pi.ingredient_occurrence_id
WITH p, collect(pi.name) AS ingredients
OPTIONAL MATCH (co:Company)-[:MANUFACTURES]->(p)
RETURN p.name AS 제품, p.report_no AS 품목보고번호, co.name AS 업체, ingredients AS 원재료
ORDER BY 제품
