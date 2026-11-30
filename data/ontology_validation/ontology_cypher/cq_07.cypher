MATCH (v:ViolationType)-[r:DEFINED_BY]->(p:LegalProvision)
     MATCH (p)-[:PART_OF]->(law:LegalDocument)
     MATCH (e:Evidence {evidence_id:r.evidence_id})-[:EVIDENCE_FROM]->(p)
     RETURN 'T-LAW-8-1-' + toString(p.item) AS triple_id,
            'ViolationType' AS subject_class, v.code AS subject_id, v.rule_version AS rule_version,
            type(r) AS predicate, 'LegalProvision' AS object_class, p.provision_id AS object_id,
            '법령 규칙' AS assertion_type, p.text AS 법령문구,
            law.title AS 법령명, law.promulgation_no AS 공포번호, law.effective_from AS 시행일,
            e.source_id AS source_id, e.source_path AS 출처파일, e.source_span AS 원문위치,
            e.quote AS quote, e.evidence_id AS evidence_id,
            e.review_status AS 확인상태 ORDER BY p.item
