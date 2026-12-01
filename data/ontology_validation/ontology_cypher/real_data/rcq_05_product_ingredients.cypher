// CQ-05(실데이터) 제품의 원재료와 제조 업체 — Product → ProductIngredient, Company → Product
MATCH (p:Product)-[:CONTAINS]->(pi:ProductIngredient)
OPTIONAL MATCH (co:Company)-[:MANUFACTURES]->(p)
RETURN p.name AS 제품, p.report_no AS 품목보고번호, co.name AS 업체, collect(pi.name)[..10] AS 원재료
ORDER BY 제품
