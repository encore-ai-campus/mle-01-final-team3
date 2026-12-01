UNWIND $nodes AS row
MATCH (existing:$(row.label))
WHERE existing[row.id_key] = row.id
SET existing.fixture_key = row.key,
    existing.fixture_id = $fixture_id,
    existing += row.properties
RETURN count(*) AS migrated_nodes;
