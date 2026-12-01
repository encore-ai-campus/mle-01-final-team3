UNWIND $relationships AS row
MATCH (source:$(row.from.label))
WHERE source[row.from.id_key] = row.from.id
MATCH (target:$(row.to.label))
WHERE target[row.to.id_key] = row.to.id
MERGE (source)-[r:$(row.type)]->(target)
SET r += row.properties
RETURN count(*) AS loaded_relationships;
