# 실데이터 CQ PROFILE 계획

```text
### rcq_01_claim_violation.cypher — CQ-01(실데이터) 광고 표현에 적용되는 위반 유형 — 처분·사례 원문의 표현과 위반 유형, 근거 원문
ProduceResults@kgeval  rows=2 dbHits=0  표현, 위반코드, 상태, 출처청크, 근거인용
  Projection@kgeval  rows=2 dbHits=0  cache[r.source_chunk_id] AS 출처청크, cache[ev.quote] AS 근거인용, cache[r.status] AS 상태
    Sort@kgeval  rows=2 dbHits=0  위반코드 ASC, 표현 ASC
      Projection@kgeval  rows=2 dbHits=0  cache[v.code] AS 위반코드, cache[c.text] AS 표현
        Apply@kgeval  rows=2 dbHits=0  
          Filter@kgeval  rows=2 dbHits=8  (c:AdvertisementClaim AND v:ViolationType)
            DirectedRelationshipTypeScan@kgeval  rows=2 dbHits=3  (c)-[r:INDICATES_RISK_OF]->(v)
          Optional@kgeval  rows=2 dbHits=0  r, c, v
            CacheProperties@kgeval  rows=2 dbHits=18  cache[ev.quote], cache[c.text], cache[v.code], cache[r.source_chunk_id], cache[r.status]
              Filter@kgeval  rows=2 dbHits=4  ch:Chunk
                Expand(All)@kgeval  rows=2 dbHits=4  (ev)-[:CITES]->(ch)
                  Filter@kgeval  rows=2 dbHits=4  ev:Evidence
                    Expand(All)@kgeval  rows=2 dbHits=4  (c)-[:ASSERTS]->(ev)
                      Argument@kgeval  rows=2 dbHits=0  c, r, v
```

```text
### rcq_02_disease_claims.cypher — CQ-02(실데이터) 질병 예방·치료 표현 — 별표1 1호(질병 예방·치료 오인) 계열로 분류된 표현과 처분
ProduceResults@kgeval  rows=0 dbHits=0  출처유형, 처분_사례, 표현, 위반코드
  Projection@kgeval  rows=0 dbHits=0  labels(src)[$autoint_1] AS 출처유형, coalesce(cache[src.name], cache[src.entity_id]) AS 처분_사례, c.text AS 표현, cache[v.code] AS 위반코드
    CacheProperties@kgeval  rows=0 dbHits=0  cache[src.name], cache[src.entity_id]
      Expand(All)@kgeval  rows=0 dbHits=0  (c)<-[:CONTAINS_EXPRESSION]-(src)
        Filter@kgeval  rows=0 dbHits=4  cache[v.code] STARTS WITH $autostring_0 AND (c:AdvertisementClaim AND v:ViolationType)
          DirectedRelationshipTypeScan@kgeval  rows=2 dbHits=3  (c)-[:INDICATES_RISK_OF]->(v)
```

```text
### rcq_03_claim_vs_functional.cypher — CQ-03/04(실데이터) 광고 표현과 인정 기능성 문구 비교 — 광고 표현 문자열이 인정 기능성 문구에 들어 있는가
ProduceResults@kgeval  rows=122 dbHits=0  광고표현, 인정원료, 인정기능성, 인정출처
  Projection@kgeval  rows=122 dbHits=488  i.name AS 인정원료, cache[fc.text] AS 인정기능성, fc.source_chunk_id AS 인정출처
    Sort@kgeval  rows=122 dbHits=0  광고표현 ASC
      Projection@kgeval  rows=122 dbHits=0  cache[c.text] AS 광고표현
        Filter@kgeval  rows=122 dbHits=0  cache[fc.text] CONTAINS cache[c.text]
          CartesianProduct@kgeval  rows=39195 dbHits=0  
            Filter@kgeval  rows=65 dbHits=65  size(cache[c.text]) >= $autoint_0
              NodeByLabelScan@kgeval  rows=65 dbHits=66  c:AdvertisementClaim
            CacheProperties@kgeval  rows=603 dbHits=603  cache[fc.text]
              Filter@kgeval  rows=603 dbHits=1206  i:Ingredient
                Expand(All)@kgeval  rows=603 dbHits=603  (fc)<-[:HAS_CLAIM]-(i)
                  NodeByLabelScan@kgeval  rows=603 dbHits=604  fc:FunctionalClaim
```

```text
### rcq_05_product_ingredients.cypher — CQ-05(실데이터) 제품의 원재료와 제조 업체 — Product → ProductIngredient, Company → Product
ProduceResults@kgeval  rows=603 dbHits=0  제품, 품목보고번호, 업체, 원재료
  Projection@kgeval  rows=603 dbHits=0  anon_4[..$autoint_0] AS 원재료
    Sort@kgeval  rows=603 dbHits=0  제품 ASC
      EagerAggregation@kgeval  rows=603 dbHits=14880  cache[p.name] AS 제품, cache[p.report_no] AS 품목보고번호, co.name AS 업체, collect(pi.name) AS anon_4
        OptionalExpand(All)@kgeval  rows=3720 dbHits=11160  (p)<-[:MANUFACTURES]-(co) WHERE co:Company
          Filter@kgeval  rows=3720 dbHits=7442  pi:ProductIngredient
            Expand(All)@kgeval  rows=3721 dbHits=3721  (p)-[:CONTAINS]->(pi)
              CacheProperties@kgeval  rows=906 dbHits=1812  cache[p.name], cache[p.report_no]
                NodeByLabelScan@kgeval  rows=906 dbHits=907  p:Product
```

```text
### rcq_05b_ingredient_function.cypher — CQ-05b(실데이터) 원료의 인정 기능성 — Ingredient → FunctionalClaim
ProduceResults@kgeval  rows=603 dbHits=0  원료, 인정번호, 기능성, 출처청크
  Projection@kgeval  rows=603 dbHits=3618  i.official_id AS 인정번호, fc.text AS 기능성, r.source_chunk_id AS 출처청크
    Sort@kgeval  rows=603 dbHits=0  원료 ASC
      Projection@kgeval  rows=603 dbHits=1206  i.name AS 원료
        Filter@kgeval  rows=603 dbHits=1206  i:Ingredient
          Expand(All)@kgeval  rows=603 dbHits=603  (fc)<-[r:HAS_CLAIM]-(i)
            NodeByLabelScan@kgeval  rows=603 dbHits=604  fc:FunctionalClaim
```

```text
### rcq_07_violation_provision_source.cypher — CQ-07(실데이터) 위반 유형의 법령 조항과 원문 출처 — ViolationType → LegalProvision → LegalDocument, 근거 원문·시행일
ProduceResults@kgeval  rows=48 dbHits=94  위반코드, 조항ID, 법령명, 번호, 시행일, 시행일근거
  Projection@kgeval  rows=48 dbHits=95  cache[ch.effective_from_basis] AS 시행일근거, cache[ch.effective_from] AS 시행일, coalesce(cache[ld.name], cache[ld.title], cache[ch.law_name]) AS 법령명, cache[ch.notice_no] AS 번호, cache[p.provision_id] AS 조항ID
    CacheProperties@kgeval  rows=48 dbHits=148  cache[ch.notice_no], cache[ch.effective_from_basis], cache[ch.effective_from], cache[ch.law_name], cache[ld.name], cache[ld.title]
      OptionalExpand(All)@kgeval  rows=48 dbHits=98  (p)-[:PART_OF]->(ld) WHERE ld:LegalDocument
        Apply@kgeval  rows=48 dbHits=0  
          Filter@kgeval  rows=48 dbHits=96  p:LegalProvision
            Expand(All)@kgeval  rows=48 dbHits=73  (v)-[anon_0:DEFINED_BY]->(p)
              Sort@kgeval  rows=25 dbHits=0  위반코드 ASC
                Projection@kgeval  rows=25 dbHits=25  v.code AS 위반코드
                  NodeByLabelScan@kgeval  rows=25 dbHits=26  v:ViolationType
          Optional@kgeval  rows=48 dbHits=0  v, 위반코드, anon_0, p
            NodeUniqueIndexSeek@kgeval  rows=1 dbHits=145  UNIQUE ch:Chunk(chunk_id) WHERE chunk_id = cache[p.provision_id]
```

```text
### rcq_11_enforcement_multihop.cypher — RCQ-11(실데이터) 처분 멀티홉 — 업체 ← 처분 → 근거 조항 → 법령(시행일), 처분 원문 청크
ProduceResults@kgeval  rows=40 dbHits=0  업체, 처분, 근거조항, 법령명, 시행일, 처분원문청크
  Projection@kgeval  rows=40 dbHits=160  cache[lp_chunk.effective_from] AS 시행일, cache[lp_chunk.law_name] AS 법령명, g.source_chunk_id AS 처분원문청크, cache[p.provision_id] AS 근거조항, ea.name AS 처분
    CacheProperties@kgeval  rows=40 dbHits=93  cache[lp_chunk.law_name], cache[lp_chunk.effective_from]
      Sort@kgeval  rows=40 dbHits=0  업체 ASC
        Projection@kgeval  rows=40 dbHits=80  co.name AS 업체
          Apply@kgeval  rows=40 dbHits=0  
            Filter@kgeval  rows=40 dbHits=80  co:Company
              Expand(All)@kgeval  rows=40 dbHits=80  (ea)-[anon_0:ISSUED_FOR]->(co)
                Filter@kgeval  rows=40 dbHits=80  ea:EnforcementAction
                  Expand(All)@kgeval  rows=40 dbHits=1274  (p)<-[g:GROUNDED_IN]-(ea)
                    CacheProperties@kgeval  rows=1234 dbHits=2468  cache[p.provision_id]
                      Filter@kgeval  rows=1234 dbHits=2468  p:LegalProvision
                        Expand(All)@kgeval  rows=1234 dbHits=1234  (ld)<-[anon_1:PART_OF]-(p)
                          NodeByLabelScan@kgeval  rows=39 dbHits=40  ld:LegalDocument
            Optional@kgeval  rows=40 dbHits=0  g, anon_0, ea, p, co, ld, anon_1
              NodeUniqueIndexSeek@kgeval  rows=31 dbHits=71  UNIQUE lp_chunk:Chunk(chunk_id) WHERE chunk_id = cache[p.provision_id]
```

```text
### rcq_12_provenance_trace.cypher — RCQ-12(실데이터) 출처 역추적 — 도메인 관계 → Evidence → Chunk → Document (법령명·시행일·인용)
ProduceResults@kgeval  rows=16774 dbHits=0  주어, 술어, 목적어, 상태, 문서, 문서제목, 청크, 법령명, 시행일, 인용
  Projection@kgeval  rows=16774 dbHits=46826  labels(s)[$autoint_0] AS 주어, cache[ch.effective_from] AS 시행일, cache[ev.predicate] AS 술어, left(cache[ev.quote], $autoint_2) AS 인용, cache[ch.law_name] AS 법령명, cache[ev.verification_status] AS 상태, cache[ch.chunk_id] AS 청크, cache[d.document_id] AS 문서, cache[d.title] AS 문서제목, labels(o)[$autoint_1] AS 목적어
    CacheProperties@kgeval  rows=16774 dbHits=67096  cache[ev.predicate], cache[ev.verification_status], cache[ev.quote]
      Expand(All)@kgeval  rows=16774 dbHits=33548  (ev)<-[:ASSERTS]-(s)
        Expand(All)@kgeval  rows=16774 dbHits=33548  (ev)-[:OBJECT]->(o)
          Filter@kgeval  rows=16774 dbHits=33548  ev:Evidence
            Expand(All)@kgeval  rows=16774 dbHits=26169  (ch)<-[:CITES]-(ev)
              CacheProperties@kgeval  rows=9395 dbHits=22075  cache[ch.law_name], cache[ch.chunk_id], cache[ch.effective_from]
                Filter@kgeval  rows=9395 dbHits=18814  ch:Chunk
                  Expand(All)@kgeval  rows=9395 dbHits=9395  (d)-[:HAS_CHUNK]->(ch)
                    CacheProperties@kgeval  rows=158 dbHits=348  cache[d.document_id], cache[d.title]
                      NodeByLabelScan@kgeval  rows=158 dbHits=159  d:Document
```