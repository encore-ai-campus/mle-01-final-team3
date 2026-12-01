MATCH (d:ReviewDecision {decision_type:'AI', result:'UNSUITABLE'})-[:ANALYZES]->(c:AdvertisementClaim)
     OPTIONAL MATCH (c)-[:INDICATES_RISK_OF]->(v:ViolationType)
     RETURN d.decision_id AS 판단ID, d.result AS 결과, d.rationale AS 사유,
            c.claim_id AS 표현ID, c.text AS 표현, v.code AS 위반코드,
            d.data_status AS 데이터구분 ORDER BY 판단ID
