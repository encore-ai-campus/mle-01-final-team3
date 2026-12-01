// 스키마 v1.2 이전 픽스처 관계 정리(멱등). 온톨로지 v1.1 §5 방향과 다른 옛 관계를 지운다.
// 1) ReviewDecision-[:INDICATES_RISK_OF]->ViolationType (주어는 AdvertisementClaim)
// 2) Advertisement-[:ADVERTISED_AS]->Product (방향은 Product → Advertisement)
// 3) Product-[:CONTAINS]->Ingredient 직결 (실제 그래프는 Product → ProductIngredient → Ingredient)
CALL {
  MATCH (d:ReviewDecision {fixture_id: $fixture_id})-[old:INDICATES_RISK_OF]->()
  DELETE old
  RETURN count(old) AS removed_decision_risk
}
CALL {
  MATCH (:Advertisement {fixture_id: $fixture_id})-[old:ADVERTISED_AS]->(:Product)
  DELETE old
  RETURN count(old) AS removed_reversed_advertised_as
}
CALL {
  MATCH (:Product {fixture_id: $fixture_id})-[old:CONTAINS]->(:Ingredient)
  DELETE old
  RETURN count(old) AS removed_direct_contains
}
RETURN removed_decision_risk, removed_reversed_advertised_as, removed_direct_contains;
