UNWIND $nodes AS row
MERGE (n:$(row.label) {fixture_key: row.key})
SET n[row.id_key] = row.id,
    n.fixture_id = $fixture_id,
    n += row.properties
RETURN count(*) AS loaded_nodes;
