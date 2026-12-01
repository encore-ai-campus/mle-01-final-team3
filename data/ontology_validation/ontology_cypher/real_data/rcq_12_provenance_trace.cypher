// RCQ-12(실데이터) 출처 역추적 — 도메인 관계 → Evidence → Chunk → Document (법령명·시행일·인용)
MATCH (s)-[:ASSERTS]->(ev:Evidence)-[:OBJECT]->(o)
MATCH (ev)-[:CITES]->(ch:Chunk)<-[:HAS_CHUNK]-(d:Document)
RETURN labels(s)[0] AS 주어, ev.predicate AS 술어, labels(o)[0] AS 목적어, ev.verification_status AS 상태,
       d.document_id AS 문서, d.title AS 문서제목, ch.chunk_id AS 청크, ch.law_name AS 법령명, ch.effective_from AS 시행일,
       left(ev.quote, 80) AS 인용
