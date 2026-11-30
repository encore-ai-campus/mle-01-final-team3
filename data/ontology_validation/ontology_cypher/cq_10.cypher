MATCH (d:ReviewDecision)-[:HAS_LEGAL_REVIEW]->(lr:LegalReview)
     OPTIONAL MATCH (lr)-[:REQUIRES_FOLLOW_UP]->(t:FollowUpTask)
     RETURN d.decision_id AS 판단ID, d.result AS AI결과, lr.result AS 법무검토,
            CASE WHEN t IS NULL THEN '게시 가능 여부 미확정'
                 WHEN t.status='OPEN' THEN '수정·재심의 후 판단'
                 ELSE '후속업무 완료; 게시상태 별도확인' END AS 게시상태,
            d.data_status AS 데이터구분
