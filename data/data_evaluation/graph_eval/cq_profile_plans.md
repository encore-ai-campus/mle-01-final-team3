# 실데이터 CQ PROFILE 계획

```text
### rcq_01_claim_violation.cypher — CQ-01(실데이터) 광고 표현에 적용되는 위반 유형 — 처분·사례 원문의 표현과 위반 유형, 근거 원문
ProduceResults@kgeval  rows=75 dbHits=0  표현, 위반코드, 상태, 출처청크, 근거인용
  Projection@kgeval  rows=75 dbHits=0  cache[r.source_chunk_id] AS 출처청크, cache[ev.quote] AS 근거인용, cache[r.status] AS 상태
    Apply@kgeval  rows=75 dbHits=0  
      Sort@kgeval  rows=75 dbHits=0  위반코드 ASC, 표현 ASC
        Projection@kgeval  rows=75 dbHits=150  cache[v.code] AS 위반코드, c.text AS 표현
          Filter@kgeval  rows=75 dbHits=150  c:AdvertisementClaim
            Expand(All)@kgeval  rows=75 dbHits=75  (v)<-[r:INDICATES_RISK_OF]-(c)
              CacheProperties@kgeval  rows=29 dbHits=29  cache[v.code]
                NodeByLabelScan@kgeval  rows=29 dbHits=30  v:ViolationType
      Optional@kgeval  rows=75 dbHits=0  표현, r, 위반코드, c, v
        Filter@kgeval  rows=75 dbHits=150  ch:Chunk
          Expand(All)@kgeval  rows=75 dbHits=75  (ev)-[:CITES]->(ch)
            CacheProperties@kgeval  rows=75 dbHits=448  cache[r.source_chunk_id], cache[r.status], cache[ev.quote]
              NodeUniqueIndexSeek@kgeval  rows=75 dbHits=152  UNIQUE ev:Evidence(evidence_id) WHERE evidence_id = r.evidence_id
```

```text
### rcq_02_disease_claims.cypher — CQ-02(실데이터) 질병 예방·치료 표현 — 별표1 1호(질병 예방·치료 오인) 계열로 분류된 표현과 처분
ProduceResults@kgeval  rows=24 dbHits=0  출처유형, 처분_사례, 표현, 위반코드
  Projection@kgeval  rows=24 dbHits=72  labels(src)[$autoint_2] AS 출처유형, coalesce(cache[src.name], cache[src.entity_id]) AS 처분_사례, c.text AS 표현, cache[v.code] AS 위반코드
    CacheProperties@kgeval  rows=24 dbHits=72  cache[src.name], cache[src.entity_id]
      Expand(All)@kgeval  rows=24 dbHits=48  (c)<-[:CONTAINS_EXPRESSION]-(src)
        Filter@kgeval  rows=24 dbHits=48  c:AdvertisementClaim
          Expand(All)@kgeval  rows=24 dbHits=24  (v)<-[:INDICATES_RISK_OF]-(c)
            Filter@kgeval  rows=5 dbHits=29  (cache[v.code] STARTS WITH $autostring_0 OR cache[v.code] = $autostring_1)
              NodeByLabelScan@kgeval  rows=29 dbHits=30  v:ViolationType
```

```text
### rcq_03_claim_vs_functional.cypher — CQ-03/04(실데이터) 광고 표현과 인정 기능성 문구 비교 — 광고 표현 문자열이 인정 기능성 문구에 들어 있는가
ProduceResults@kgeval  rows=1196 dbHits=0  광고표현, 인정원료, 인정기능성, 인정출처
  Projection@kgeval  rows=1196 dbHits=0  cache[i.name] AS 인정원료, cache[fc.text] AS 인정기능성, cache[fc.source_chunk_id] AS 인정출처
    Sort@kgeval  rows=1196 dbHits=0  광고표현 ASC
      Projection@kgeval  rows=1196 dbHits=0  cache[c.text] AS 광고표현
        Filter@kgeval  rows=1196 dbHits=0  cache[fc.text] CONTAINS cache[c.text]
          CartesianProduct@kgeval  rows=278610 dbHits=0  
            Filter@kgeval  rows=502 dbHits=507  size(cache[c.text]) >= $autoint_0
              NodeByLabelScan@kgeval  rows=507 dbHits=508  c:AdvertisementClaim
            CacheProperties@kgeval  rows=555 dbHits=2220  cache[fc.text], cache[i.name], cache[fc.source_chunk_id]
              Filter@kgeval  rows=555 dbHits=1110  i:Ingredient
                Expand(All)@kgeval  rows=555 dbHits=555  (fc)<-[:HAS_CLAIM]-(i)
                  NodeByLabelScan@kgeval  rows=555 dbHits=556  fc:FunctionalClaim
```

```text
### rcq_05_product_ingredients.cypher — CQ-05(실데이터) 제품의 원재료와 제조 업체 — Product → ProductIngredient, Company → Product
ProduceResults@kgeval  rows=603 dbHits=0  제품, 품목보고번호, 업체, 원재료
  Projection@kgeval  rows=603 dbHits=0  anon_2[..$autoint_0] AS 원재료
    Sort@kgeval  rows=603 dbHits=0  제품 ASC
      EagerAggregation@kgeval  rows=603 dbHits=26388  cache[p.name] AS 제품, cache[p.report_no] AS 품목보고번호, co.name AS 업체, collect(pi.name) AS anon_2
        OptionalExpand(All)@kgeval  rows=6597 dbHits=19791  (p)<-[:MANUFACTURES]-(co) WHERE co:Company
          Filter@kgeval  rows=6597 dbHits=13194  pi:ProductIngredient
            Expand(All)@kgeval  rows=6597 dbHits=6597  (p)-[:CONTAINS]->(pi)
              CacheProperties@kgeval  rows=904 dbHits=1820  cache[p.name], cache[p.report_no]
                NodeByLabelScan@kgeval  rows=904 dbHits=905  p:Product
```

```text
### rcq_05b_ingredient_function.cypher — CQ-05b(실데이터) 원료의 인정 기능성 — Ingredient → FunctionalClaim
ProduceResults@kgeval  rows=555 dbHits=0  원료, 인정번호, 기능성, 출처청크
  Projection@kgeval  rows=555 dbHits=3330  i.official_id AS 인정번호, fc.text AS 기능성, r.source_chunk_id AS 출처청크
    Sort@kgeval  rows=555 dbHits=0  원료 ASC
      Projection@kgeval  rows=555 dbHits=1110  i.name AS 원료
        Filter@kgeval  rows=555 dbHits=1110  i:Ingredient
          Expand(All)@kgeval  rows=555 dbHits=555  (fc)<-[r:HAS_CLAIM]-(i)
            NodeByLabelScan@kgeval  rows=555 dbHits=556  fc:FunctionalClaim
```

```text
### rcq_07_violation_provision_source.cypher — CQ-07(실데이터) 위반 유형의 법령 조항과 원문 출처 — ViolationType → LegalProvision → LegalDocument, 근거 원문·시행일
ProduceResults@kgeval  rows=52 dbHits=102  위반코드, 조항ID, 법령명, 번호, 시행일, 시행일근거
  Projection@kgeval  rows=52 dbHits=52  cache[ch.effective_from_basis] AS 시행일근거, cache[ch.effective_from] AS 시행일, coalesce(cache[ld.name], cache[ld.title], cache[ch.law_name]) AS 법령명, cache[ch.notice_no] AS 번호, cache[p.provision_id] AS 조항ID
    CacheProperties@kgeval  rows=52 dbHits=364  cache[ch.notice_no], cache[ch.effective_from_basis], cache[ch.effective_from], cache[ch.law_name], cache[ld.name], cache[ld.title]
      OptionalExpand(All)@kgeval  rows=52 dbHits=106  (p)-[:PART_OF]->(ld) WHERE ld:LegalDocument
        Apply@kgeval  rows=52 dbHits=0  
          Filter@kgeval  rows=52 dbHits=104  p:LegalProvision
            Expand(All)@kgeval  rows=52 dbHits=81  (v)-[anon_0:DEFINED_BY]->(p)
              Sort@kgeval  rows=29 dbHits=0  위반코드 ASC
                Projection@kgeval  rows=29 dbHits=29  v.code AS 위반코드
                  NodeByLabelScan@kgeval  rows=29 dbHits=30  v:ViolationType
          Optional@kgeval  rows=52 dbHits=0  v, 위반코드, anon_0, p
            NodeUniqueIndexSeek@kgeval  rows=52 dbHits=208  UNIQUE ch:Chunk(chunk_id) WHERE chunk_id = cache[p.provision_id]
```

```text
### rcq_11_enforcement_multihop.cypher — RCQ-11(실데이터) 처분 멀티홉 — 업체 ← 처분 → 근거 조항 → 법령(시행일), 처분 원문 청크
ProduceResults@kgeval  rows=2300 dbHits=0  업체, 처분, 근거조항, 법령명, 시행일, 처분원문청크
  Projection@kgeval  rows=2300 dbHits=9200  cache[lp_chunk.effective_from] AS 시행일, cache[lp_chunk.law_name] AS 법령명, g.source_chunk_id AS 처분원문청크, cache[p.provision_id] AS 근거조항, ea.name AS 처분
    CacheProperties@kgeval  rows=2300 dbHits=6900  cache[lp_chunk.law_name], cache[lp_chunk.effective_from]
      Sort@kgeval  rows=2300 dbHits=0  업체 ASC
        Projection@kgeval  rows=2300 dbHits=4600  co.name AS 업체
          Apply@kgeval  rows=2300 dbHits=0  
            Filter@kgeval  rows=2300 dbHits=4600  co:Company
              Expand(All)@kgeval  rows=2300 dbHits=4600  (ea)-[anon_0:ISSUED_FOR]->(co)
                Filter@kgeval  rows=2300 dbHits=4600  ea:EnforcementAction
                  Expand(All)@kgeval  rows=2300 dbHits=3533  (p)<-[g:GROUNDED_IN]-(ea)
                    CacheProperties@kgeval  rows=1233 dbHits=2470  cache[p.provision_id]
                      Filter@kgeval  rows=1233 dbHits=2470  p:LegalProvision
                        Expand(All)@kgeval  rows=1233 dbHits=1233  (ld)<-[anon_1:PART_OF]-(p)
                          NodeByLabelScan@kgeval  rows=36 dbHits=37  ld:LegalDocument
            Optional@kgeval  rows=2300 dbHits=0  g, anon_0, ea, p, co, ld, anon_1
              NodeUniqueIndexSeek@kgeval  rows=2300 dbHits=4600  UNIQUE lp_chunk:Chunk(chunk_id) WHERE chunk_id = cache[p.provision_id]
```

```text
### rcq_12_provenance_trace.cypher — RCQ-12(실데이터) 출처 역추적 — 도메인 관계 → Evidence → Chunk → Document (법령명·시행일·인용)
ProduceResults@kgeval  rows=23260 dbHits=0  주어, 술어, 목적어, 상태, 문서, 문서제목, 청크, 법령명, 시행일, 인용
  Projection@kgeval  rows=23260 dbHits=61125  labels(s)[$autoint_0] AS 주어, cache[ch.effective_from] AS 시행일, cache[ev.predicate] AS 술어, left(cache[ev.quote], $autoint_2) AS 인용, cache[ch.law_name] AS 법령명, cache[ev.verification_status] AS 상태, cache[ch.chunk_id] AS 청크, cache[d.document_id] AS 문서, cache[d.title] AS 문서제목, labels(o)[$autoint_1] AS 목적어
    CacheProperties@kgeval  rows=23260 dbHits=93040  cache[ev.predicate], cache[ev.verification_status], cache[ev.quote]
      Expand(All)@kgeval  rows=23260 dbHits=46520  (ev)<-[:ASSERTS]-(s)
        Expand(All)@kgeval  rows=23260 dbHits=46568  (ev)-[:OBJECT]->(o)
          Filter@kgeval  rows=23308 dbHits=46616  ev:Evidence
            Expand(All)@kgeval  rows=23308 dbHits=33677  (ch)<-[:CITES]-(ev)
              CacheProperties@kgeval  rows=10369 dbHits=24067  cache[ch.law_name], cache[ch.chunk_id], cache[ch.effective_from]
                Filter@kgeval  rows=10369 dbHits=20768  ch:Chunk
                  Expand(All)@kgeval  rows=10369 dbHits=10369  (d)-[:HAS_CHUNK]->(ch)
                    CacheProperties@kgeval  rows=161 dbHits=368  cache[d.document_id], cache[d.title]
                      NodeByLabelScan@kgeval  rows=161 dbHits=162  d:Document
```

```text
### rcq_13_product_functional_multihop.cypher — RCQ-13(실데이터) 제품의 주된 기능성 멀티홉 — 제품 → 원재료 → (규칙 매핑) 표준 원료 → 인정 기능성, 매핑 상태·출처
ProduceResults@kgeval  rows=114 dbHits=226  제품, 업체, 원재료표기, 표준원료, 인정번호, 인정기능성, 매핑상태, 기능성출처
  Projection@kgeval  rows=114 dbHits=684  cache[fc.text] AS 인정기능성, pi.name AS 원재료표기, m.status AS 매핑상태, cache[i.official_id] AS 인정번호, cache[h.source_chunk_id] AS 기능성출처, co.name AS 업체
    OptionalExpand(All)@kgeval  rows=114 dbHits=230  (p)<-[:MANUFACTURES]-(co) WHERE co:Company
      Sort@kgeval  rows=114 dbHits=0  제품 ASC, 표준원료 ASC
        Projection@kgeval  rows=114 dbHits=228  p.name AS 제품, cache[i.name] AS 표준원료
          Filter@kgeval  rows=114 dbHits=228  p:Product
            Expand(All)@kgeval  rows=114 dbHits=228  (pi)<-[:CONTAINS]-(p)
              Filter@kgeval  rows=114 dbHits=228  pi:ProductIngredient
                Expand(All)@kgeval  rows=114 dbHits=669  (i)<-[m:REFERS_TO]-(pi)
                  CacheProperties@kgeval  rows=555 dbHits=2775  cache[i.name], cache[h.source_chunk_id], cache[i.official_id], cache[fc.text]
                    Filter@kgeval  rows=555 dbHits=1110  i:Ingredient
                      Expand(All)@kgeval  rows=555 dbHits=555  (fc)<-[h:HAS_CLAIM]-(i)
                        NodeByLabelScan@kgeval  rows=555 dbHits=556  fc:FunctionalClaim
```

```text
### rcq_14_case_classification_law.cypher — RCQ-14(실데이터) 사례·처분의 위반 분류 근거 — Case·EnforcementAction → ViolationType → LegalProvision → LegalDocument, 근거 인용
ProduceResults@kgeval  rows=18 dbHits=34  출처유형, 사례_처분, 위반코드, 근거조항, 법령명, 근거인용
  Projection@kgeval  rows=18 dbHits=54  p.provision_id AS 근거조항, left(cache[ev.quote], $autoint_1) AS 근거인용, labels(src)[$autoint_0] AS 출처유형, coalesce(cache[ld.name], cache[ld.title]) AS 법령명, coalesce(cache[src.name], cache[src.title], cache[src.entity_id]) AS 사례_처분
    CacheProperties@kgeval  rows=18 dbHits=54  cache[ld.name], cache[ld.title]
      OptionalExpand(All)@kgeval  rows=18 dbHits=72  (p)-[:PART_OF]->(ld) WHERE ld:LegalDocument
        OptionalExpand(All)@kgeval  rows=18 dbHits=31  (v)-[:DEFINED_BY]->(p) WHERE p:LegalProvision
          CacheProperties@kgeval  rows=11 dbHits=55  cache[src.name], cache[src.title], cache[src.entity_id], cache[ev.quote]
            Apply@kgeval  rows=11 dbHits=0  
              Sort@kgeval  rows=11 dbHits=0  위반코드 ASC
                Projection@kgeval  rows=11 dbHits=11  v.code AS 위반코드
                  Filter@kgeval  rows=11 dbHits=11  src:Case|EnforcementAction
                    Expand(All)@kgeval  rows=11 dbHits=11  (v)<-[r:CLASSIFIED_AS]-(src)
                      NodeByLabelScan@kgeval  rows=29 dbHits=30  v:ViolationType
              Optional@kgeval  rows=11 dbHits=0  v, r, src, 위반코드
                NodeUniqueIndexSeek@kgeval  rows=11 dbHits=44  UNIQUE ev:Evidence(evidence_id) WHERE evidence_id = r.evidence_id
```