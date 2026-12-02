# 픽스처 CQ PROFILE 계획 (스키마 v1.2, Neo4j 2026.10.2, 2026-12-02T00:27:07.017206+00:00)

로컬 `neo4j` DB의 CQ 픽스처(대부분 가상 데이터, CQ-07만 실제 법령 원문)에 PROFILE 을 1회 실행한 계획이다.

### CQ-01 — 광고 표현에 적용되는 위반 유형 (rows=1, dbHits=18, server_ms=122)
```text
ProduceResults@neo4j  rows=1 dbHits=0  광고ID, 광고표현, 위반코드, 위반유형, 데이터구분
  Projection@neo4j  rows=1 dbHits=4  cache[ad.advertisement_id] AS 광고ID, v.name AS 위반유형, coalesce(r.data_status, cache[c.data_status]) AS 데이터구분, cache[c.text] AS 광고표현
    CacheProperties@neo4j  rows=1 dbHits=3  cache[c.data_status], cache[c.text]
      Sort@neo4j  rows=1 dbHits=0  위반코드 ASC
        Projection@neo4j  rows=1 dbHits=2  v.code AS 위반코드
          OptionalExpand(All)@neo4j  rows=1 dbHits=4  (c)-[r:INDICATES_RISK_OF]->(v) WHERE v:ViolationType
            Filter@neo4j  rows=1 dbHits=2  c:AdvertisementClaim
              Expand(All)@neo4j  rows=1 dbHits=1  (ad)-[:HAS_CLAIM]->(c)
                NodeUniqueIndexSeek@neo4j  rows=1 dbHits=2  UNIQUE ad:Advertisement(advertisement_id) WHERE advertisement_id = $autostring_0, cache[ad.advertisement_id]
```

### CQ-02 — 일반식품의 질병 예방·치료 표현 여부 (rows=1, dbHits=27, server_ms=115)
```text
ProduceResults@neo4j  rows=1 dbHits=0  제품ID, 식품유형, 표현, 위험유형, 데이터구분
  Projection@neo4j  rows=1 dbHits=3  c.text AS 표현, cache[p.product_id] AS 제품ID, cache[p.legal_product_type] AS 식품유형, cache[v.code] AS 위험유형, r.data_status AS 데이터구분
    CacheProperties@neo4j  rows=1 dbHits=3  cache[p.product_id], cache[p.legal_product_type]
      Filter@neo4j  rows=1 dbHits=4  cache[v.code] = $autostring_1 AND v:ViolationType
        Expand(All)@neo4j  rows=1 dbHits=2  (c)-[r:INDICATES_RISK_OF]->(v)
          Filter@neo4j  rows=1 dbHits=2  c:AdvertisementClaim
            Expand(All)@neo4j  rows=1 dbHits=2  (ad)-[:HAS_CLAIM]->(c)
              Filter@neo4j  rows=1 dbHits=8  p.product_category = $autostring_0 AND (ad:Advertisement AND p:Product)
                DirectedRelationshipTypeScan@neo4j  rows=2 dbHits=3  (p)-[:ADVERTISED_AS]->(ad)
```

### CQ-03 — 건강기능식품 표현과 인정 기능성 문구 비교 (rows=1, dbHits=36, server_ms=105)
```text
ProduceResults@neo4j  rows=1 dbHits=0  제품ID, 원재료, 인정기능성, 허용문구, 데이터구분
  Projection@neo4j  rows=1 dbHits=6  cache[fc.claim_text] AS 인정기능성, ap.phrase_text AS 허용문구, p.product_id AS 제품ID, cache[fc.data_status] AS 데이터구분, i.name AS 원재료
    CacheProperties@neo4j  rows=1 dbHits=3  cache[fc.data_status], cache[fc.claim_text]
      Filter@neo4j  rows=1 dbHits=6  p.product_category = $autostring_0 AND p:Product
        Expand(All)@neo4j  rows=2 dbHits=4  (anon_1)<-[:CONTAINS]-(p)
          Filter@neo4j  rows=2 dbHits=4  anon_1:ProductIngredient
            Expand(All)@neo4j  rows=2 dbHits=3  (i)<-[:REFERS_TO]-(anon_1)
              Filter@neo4j  rows=1 dbHits=2  i:Ingredient
                Expand(All)@neo4j  rows=1 dbHits=2  (fc)<-[:HAS_CLAIM]-(i)
                  Filter@neo4j  rows=1 dbHits=4  (fc:FunctionalClaim AND ap:AllowedPhrase)
                    DirectedRelationshipTypeScan@neo4j  rows=1 dbHits=2  (fc)-[:ALLOWS]->(ap)
```

### CQ-04 — 인정 문구의 임의 변형 여부 (rows=1, dbHits=43, server_ms=168)
```text
ProduceResults@neo4j  rows=1 dbHits=0  광고표현, 허용문구, 완전일치, 테스트위험코드, 데이터구분
  Projection@neo4j  rows=1 dbHits=4  cache[ap.phrase_text] AS 허용문구, cache[c.text] = cache[ap.phrase_text] AS 완전일치, cache[c.data_status] AS 데이터구분, cache[c.text] AS 광고표현, v.code AS 테스트위험코드
    CacheProperties@neo4j  rows=1 dbHits=3  cache[c.text], cache[c.data_status]
      OptionalExpand(All)@neo4j  rows=1 dbHits=4  (c)-[:INDICATES_RISK_OF]->(v) WHERE v:ViolationType
        CartesianProduct@neo4j  rows=1 dbHits=0  
          Filter@neo4j  rows=1 dbHits=6  anon_1.product_category = $autostring_1 AND anon_1:Product
            Expand(All)@neo4j  rows=2 dbHits=4  (anon_3)<-[:CONTAINS]-(anon_1)
              Filter@neo4j  rows=2 dbHits=4  anon_3:ProductIngredient
                Expand(All)@neo4j  rows=2 dbHits=3  (anon_5)<-[:REFERS_TO]-(anon_3)
                  Filter@neo4j  rows=1 dbHits=2  anon_5:Ingredient
                    Expand(All)@neo4j  rows=1 dbHits=2  (anon_7)<-[:HAS_CLAIM]-(anon_5)
                      Filter@neo4j  rows=1 dbHits=4  (anon_7:FunctionalClaim AND ap:AllowedPhrase)
                        DirectedRelationshipTypeScan@neo4j  rows=1 dbHits=2  (anon_7)-[:ALLOWS]->(ap)
          Filter@neo4j  rows=1 dbHits=2  c:AdvertisementClaim
            Expand(All)@neo4j  rows=1 dbHits=1  (ad)-[:HAS_CLAIM]->(c)
              NodeUniqueIndexSeek@neo4j  rows=1 dbHits=2  UNIQUE ad:Advertisement(advertisement_id) WHERE advertisement_id = $autostring_0
```

### CQ-05 — 제품의 원재료와 주된 기능성 (rows=1, dbHits=32, server_ms=109)
```text
ProduceResults@neo4j  rows=1 dbHits=0  제품ID, 원재료, 기능성, 데이터구분
  Projection@neo4j  rows=1 dbHits=2  cache[p.product_id] AS 제품ID, cache[i.name] AS 원재료, fc.claim_text AS 기능성, cache[i.data_status] AS 데이터구분
    Filter@neo4j  rows=1 dbHits=2  fc:FunctionalClaim
      Expand(All)@neo4j  rows=1 dbHits=2  (i)-[:HAS_CLAIM]->(fc)
        CacheProperties@neo4j  rows=1 dbHits=5  cache[p.product_id], cache[i.name], cache[i.data_status]
          Filter@neo4j  rows=1 dbHits=6  p.product_category = $autostring_0 AND p:Product
            Expand(All)@neo4j  rows=2 dbHits=4  (anon_1)<-[:CONTAINS]-(p)
              Filter@neo4j  rows=2 dbHits=8  (anon_1:ProductIngredient AND i:Ingredient)
                DirectedRelationshipTypeScan@neo4j  rows=2 dbHits=3  (anon_1)-[:REFERS_TO]->(i)
```

### CQ-06 — 어린이 기호식품 테스트 속성과 제한 확인 대상 (rows=1, dbHits=611, server_ms=66)
```text
ProduceResults@neo4j  rows=1 dbHits=0  제품ID, 품질인증, 고열량저영양여부, 검증한계, 데이터구분
  Projection@neo4j  rows=1 dbHits=0  $autostring_1 AS 검증한계, cache[p.product_id] AS 제품ID, cache[p.data_status] AS 데이터구분, cache[p.high_calorie_low_nutrition] AS 고열량저영양여부, cache[p.quality_certified] AS 품질인증
    CacheProperties@neo4j  rows=1 dbHits=4  cache[p.product_id], cache[p.data_status], cache[p.high_calorie_low_nutrition], cache[p.quality_certified]
      Filter@neo4j  rows=1 dbHits=3  p.product_category = $autostring_0
        NodeByLabelScan@neo4j  rows=603 dbHits=604  p:Product
```

### CQ-07 — 위반 유형의 법령 조항과 원문 출처 (rows=25, dbHits=1148, server_ms=147)
```text
ProduceResults@neo4j  rows=25 dbHits=0  triple_id, subject_class, subject_id, rule_version, predicate, object_class, object_id, assertion_type, 법령문구, 법령명, 공포번호, 시행일, source_id, 출처파일, 원문위치, quote, evidence_id, 확인상태
  Projection@neo4j  rows=25 dbHits=25  $autostring_2 AS object_class, cache[v.rule_version] AS rule_version, cache[law.promulgation_no] AS 공포번호, cache[e.source_id] AS source_id, $autostring_3 AS assertion_type, cache[p.text] AS 법령문구, $autostring_0 + toString(cache[p.item]) AS triple_id, $autostring_1 AS subject_class, cache[e.source_span] AS 원문위치, cache[e.source_path] AS 출처파일, cache[law.effective_from] AS 시행일, cache[v.code] AS subject_id, cache[e.evidence_id] AS evidence_id, cache[law.title] AS 법령명, type(r) AS predicate, cache[p.provision_id] AS object_id, cache[e.review_status] AS 확인상태, cache[e.quote] AS quote
    CacheProperties@neo4j  rows=25 dbHits=400  cache[e.source_path], cache[p.provision_id], cache[p.text], cache[law.effective_from], cache[e.quote], cache[v.code], cache[law.promulgation_no], cache[e.source_span], cache[e.review_status], cache[e.source_id], cache[law.title], cache[v.rule_version]
      Sort@neo4j  rows=25 dbHits=0  `p.item` ASC
        Projection@neo4j  rows=25 dbHits=50  cache[p.item] AS `p.item`
          Filter@neo4j  rows=25 dbHits=50  law:LegalDocument
            Expand(All)@neo4j  rows=25 dbHits=50  (p)-[:PART_OF]->(law)
              Filter@neo4j  rows=25 dbHits=347  cache[e.evidence_id] = r.evidence_id AND e:Evidence
                Expand(All)@neo4j  rows=99 dbHits=124  (p)<-[:EVIDENCE_FROM]-(e)
                  Filter@neo4j  rows=25 dbHits=50  p:LegalProvision
                    Expand(All)@neo4j  rows=25 dbHits=25  (v)-[r:DEFINED_BY]->(p)
                      NodeByLabelScan@neo4j  rows=26 dbHits=27  v:ViolationType
```

### CQ-08 — AI 부적합 판정의 이유와 위반 코드 (rows=2, dbHits=47, server_ms=105)
```text
ProduceResults@neo4j  rows=2 dbHits=0  판단ID, 결과, 사유, 표현ID, 표현, 위반코드, 데이터구분
  Projection@neo4j  rows=2 dbHits=4  cache[d.rationale] AS 사유, cache[c.text] AS 표현, v.code AS 위반코드, cache[d.result] AS 결과, cache[c.claim_id] AS 표현ID, cache[d.data_status] AS 데이터구분
    CacheProperties@neo4j  rows=2 dbHits=12  cache[d.rationale], cache[d.data_status], cache[c.claim_id], cache[c.text]
      Sort@neo4j  rows=2 dbHits=0  판단ID ASC
        Projection@neo4j  rows=2 dbHits=4  d.decision_id AS 판단ID
          OptionalExpand(All)@neo4j  rows=2 dbHits=8  (c)-[:INDICATES_RISK_OF]->(v) WHERE v:ViolationType
            Filter@neo4j  rows=2 dbHits=16  (d.decision_type = $autostring_0 AND cache[d.result] = $autostring_1) AND (d:ReviewDecision AND c:AdvertisementClaim)
              DirectedRelationshipTypeScan@neo4j  rows=2 dbHits=3  (d)-[:ANALYZES]->(c)
```

### CQ-09 — 부적합 표현의 대안 문구와 재심의 업무 (rows=1, dbHits=53, server_ms=170)
```text
ProduceResults@neo4j  rows=1 dbHits=0  판단ID, 기존표현, 대안문구, 후속업무, 업무상태, 데이터구분
  Projection@neo4j  rows=1 dbHits=6  c.text AS 기존표현, cache[t.status] AS 업무상태, cache[d.decision_id] AS 판단ID, cache[t.task_type] AS 후속업무, d.data_status AS 데이터구분, ap.phrase_text AS 대안문구
    CacheProperties@neo4j  rows=1 dbHits=3  cache[t.status], cache[t.task_type]
      OptionalExpand(All)@neo4j  rows=1 dbHits=4  (d)-[:GENERATES_TASK]->(t) WHERE t:FollowUpTask
        CartesianProduct@neo4j  rows=1 dbHits=0  
          Filter@neo4j  rows=1 dbHits=10  (cache[d.decision_id] = $autostring_0 AND d.result = $autostring_1) AND (d:ReviewDecision AND c:AdvertisementClaim)
            DirectedRelationshipTypeScan@neo4j  rows=2 dbHits=3  (d)-[:ANALYZES]->(c)
          Filter@neo4j  rows=1 dbHits=6  anon_1.product_category = $autostring_2 AND anon_1:Product
            Expand(All)@neo4j  rows=2 dbHits=4  (anon_3)<-[:CONTAINS]-(anon_1)
              Filter@neo4j  rows=2 dbHits=4  anon_3:ProductIngredient
                Expand(All)@neo4j  rows=2 dbHits=3  (anon_5)<-[:REFERS_TO]-(anon_3)
                  Filter@neo4j  rows=1 dbHits=2  anon_5:Ingredient
                    Expand(All)@neo4j  rows=1 dbHits=2  (anon_7)<-[:HAS_CLAIM]-(anon_5)
                      Filter@neo4j  rows=1 dbHits=4  (anon_7:FunctionalClaim AND ap:AllowedPhrase)
                        DirectedRelationshipTypeScan@neo4j  rows=1 dbHits=2  (anon_7)-[:ALLOWS]->(ap)
```

### CQ-10 — 법무 검토 후 게시 상태 확인 (rows=1, dbHits=18, server_ms=131)
```text
ProduceResults@neo4j  rows=1 dbHits=0  판단ID, AI결과, 법무검토, 게시상태, 데이터구분
  Projection@neo4j  rows=1 dbHits=4  CASE
  WHEN t IS NULL THEN $autostring_0
  WHEN t.status = $autostring_1 THEN $autostring_2
  ELSE $autostring_3
END AS 게시상태, cache[d.result] AS AI결과, cache[d.decision_id] AS 판단ID, cache[d.data_status] AS 데이터구분, lr.result AS 법무검토
    CacheProperties@neo4j  rows=1 dbHits=4  cache[d.result], cache[d.decision_id], cache[d.data_status]
      OptionalExpand(All)@neo4j  rows=1 dbHits=4  (lr)-[:REQUIRES_FOLLOW_UP]->(t) WHERE t:FollowUpTask
        Filter@neo4j  rows=1 dbHits=4  (d:ReviewDecision AND lr:LegalReview)
          DirectedRelationshipTypeScan@neo4j  rows=1 dbHits=2  (d)-[:HAS_LEGAL_REVIEW]->(lr)
```
