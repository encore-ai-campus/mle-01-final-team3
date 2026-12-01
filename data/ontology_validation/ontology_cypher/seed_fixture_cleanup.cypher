MATCH (d:ReviewDecision {fixture_id: $fixture_id})-[old:INDICATES_RISK_OF]->()
DELETE old
RETURN count(*) AS removed_legacy_edges;
