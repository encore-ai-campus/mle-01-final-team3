MERGE (law:LegalDocument {source_id: $source_id})
SET law += $law
WITH law
UNWIND $rows AS row
MERGE (p:LegalProvision {provision_id: row.provision.provision_id})
SET p += row.provision
MERGE (v:ViolationType {code: row.violation.code, rule_version: row.violation.rule_version})
SET v += row.violation
MERGE (e:Evidence {evidence_id: row.evidence.evidence_id})
SET e += row.evidence
MERGE (p)-[:PART_OF]->(law)
MERGE (e)-[:EVIDENCE_FROM]->(p)
MERGE (v)-[r:DEFINED_BY]->(p)
SET r.evidence_id = row.evidence.evidence_id,
    r.effective_from = row.provision.effective_from,
    r.assertion_type = '법령 규칙'
RETURN count(*) AS law_rows_loaded;
