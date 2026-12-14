// RCQ-12(실데이터) 출처 역추적 — 도메인 관계 → Evidence → Chunk → Document (법령명·시행일·인용)
MATCH (s)-[:ASSERTS]->(ev:Evidence)-[:OBJECT]->(o)
MATCH (ev)-[:CITES]->(ch:Chunk)<-[:HAS_CHUNK]-(d:Document)
RETURN labels(s)[0] AS 주어, ev.predicate AS 술어, labels(o)[0] AS 목적어, ev.verification_status AS 상태,
       d.document_id AS 문서, d.title AS 문서제목, ch.chunk_id AS 청크, ch.law_name AS 법령명, ch.effective_from AS 시행일,
       ev.evidence_type AS 근거유형, ev.extraction_method AS 추출방식,
       CASE WHEN ev.quote CONTAINS ' → ' THEN '합성 매핑 설명'
            WHEN ev.extraction_method = 'rule_mapping' THEN '법령 인용 또는 원문'
            ELSE '원문 인용 후보' END AS 근거표시형식,
       ev.quote AS 근거표시
