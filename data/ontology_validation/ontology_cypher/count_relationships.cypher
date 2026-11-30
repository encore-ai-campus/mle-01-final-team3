MATCH ()-[r]->()
RETURN count(r) AS relationship_count;
