// 스키마 v1.1 이전 CQ 적재분 정리(멱등).
// 1) ViolationType.violation_code → code
// 2) 법령 시드 ViolationType(픽스처 아님)에 rule_version 부여 → seed_legal 의 MERGE {code, rule_version} 가 같은 노드를 찾게 함
// 3) 중복 표현이던 LegalProvision-[:PROHIBITS]->ViolationType 삭제
// 4) 옛 CQ 전용 조항 키(LP-LAW-8-1-N) 노드 삭제 → seed_legal 이 provision_id=document_id:chunk_id 로 다시 만든다
CALL {
  MATCH (v:ViolationType)
  WHERE v.code IS NULL AND v.violation_code IS NOT NULL
  SET v.code = v.violation_code
  REMOVE v.violation_code
  RETURN count(v) AS migrated
}
CALL {
  MATCH (v:ViolationType)
  WHERE v.rule_version IS NULL AND v.fixture_id IS NULL
  SET v.rule_version = $rule_version
  RETURN count(v) AS versioned
}
CALL {
  MATCH (:LegalProvision)-[r:PROHIBITS]->(:ViolationType)
  DELETE r
  RETURN count(r) AS removed_prohibits
}
CALL {
  MATCH (p:LegalProvision)
  WHERE p.provision_id STARTS WITH 'LP-LAW-'
  DETACH DELETE p
  RETURN count(p) AS removed_legacy_provisions
}
RETURN migrated, versioned, removed_prohibits, removed_legacy_provisions;
