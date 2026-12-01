MATCH (ad:Advertisement {advertisement_id:'AD-TEST-GENERAL-001'})-[:HAS_CLAIM]->(c:AdvertisementClaim)
     OPTIONAL MATCH (c)-[r:INDICATES_RISK_OF]->(v:ViolationType)
     RETURN ad.advertisement_id AS 광고ID, c.text AS 광고표현, v.code AS 위반코드,
            v.name AS 위반유형, coalesce(r.data_status,c.data_status) AS 데이터구분 ORDER BY 위반코드
