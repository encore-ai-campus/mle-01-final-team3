"""기존 ViolationType 범위 인덱스를 복합 유일성 제약으로 교체한다."""

import pytest

from scripts.migrate_violation_type_unique import migrate


class Result:
    def __init__(self, rows=None):
        self.rows = rows or []

    def data(self):
        return self.rows

    def single(self):
        return self.rows[0]

    def consume(self):
        return None


class Session:
    def __init__(self, *, duplicates=0, missing=0, fail_create=False):
        self.duplicates, self.missing, self.fail_create = duplicates, missing, fail_create
        self.queries = []

    def run(self, query):
        self.queries.append(query)
        if query.startswith("SHOW CONSTRAINTS"):
            return Result([])
        if query.startswith("SHOW INDEXES"):
            return Result([{"name": "violationtype_code_rule_version", "type": "RANGE",
                            "labelsOrTypes": ["ViolationType"], "properties": ["code", "rule_version"]}])
        if "WHERE n > 1" in query:
            return Result([{"n": self.duplicates}])
        if "WHERE v.code IS NULL" in query:
            return Result([{"n": self.missing}])
        if query.startswith("CREATE CONSTRAINT") and self.fail_create:
            raise RuntimeError("constraint creation failed")
        return Result()


def test_migration_checks_data_before_replacing_index():
    session = Session()
    assert migrate(session)["status"] == "created"
    assert session.queries.index("DROP INDEX violationtype_code_rule_version IF EXISTS") > 2
    assert "IS UNIQUE" in session.queries[-1]


def test_migration_does_not_drop_index_when_keys_are_invalid():
    session = Session(missing=1)
    with pytest.raises(ValueError, match="missing"):
        migrate(session)
    assert not any(q.startswith("DROP INDEX") for q in session.queries)


def test_migration_restores_index_if_constraint_creation_fails():
    session = Session(fail_create=True)
    with pytest.raises(RuntimeError, match="constraint creation failed"):
        migrate(session)
    assert session.queries[-1].startswith("CREATE INDEX violationtype_code_rule_version")


def test_migration_recognizes_neo4j_node_property_uniqueness():
    class AlreadyMigrated(Session):
        def run(self, query):
            if query.startswith("SHOW CONSTRAINTS"):
                return Result([{"name": "violationtype_code_rule_version_unique",
                                "type": "NODE_PROPERTY_UNIQUENESS",
                                "properties": ["code", "rule_version"]}])
            if query.startswith("SHOW INDEXES"):
                return Result([{"name": "violationtype_code_rule_version_unique",
                                "type": "RANGE", "properties": ["code", "rule_version"]}])
            return super().run(query)

    assert migrate(AlreadyMigrated(), dry_run=True)["status"] == "existing"
