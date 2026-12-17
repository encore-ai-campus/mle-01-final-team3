-- 공유 DB VM에 Agent 전용 DB(adguard_agent)·계정(agent)과 벡터 표를 만든다.
-- VM 주인이 postgres 계정으로 한 번 실행한다. 다시 실행해도 이미 있는 것은 건너뛴다.
-- 실행법: docs/운영/공유DB_GCP_VM_pgvector.md 9-1절
--
-- 비밀번호는 이 파일에 넣지 않는다. 실행 후 \password agent 로 따로 정한다.

\set ON_ERROR_STOP on

-- 1. Agent 계정과 DB
SELECT 'CREATE ROLE agent LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent') \gexec

SELECT 'CREATE DATABASE adguard_agent OWNER agent'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'adguard_agent') \gexec

\connect adguard_agent

-- 2. pgvector 확장 (관리자 계정으로만 켤 수 있어 여기서 켠다)
CREATE EXTENSION IF NOT EXISTS vector;

-- 3. 벡터 표. agent 계정이 주인이 되도록 agent로 바꿔서 만든다
SET ROLE agent;

-- 색인 버전 하나 = 적재 한 번. 벡터를 모두 넣은 뒤 마지막에 이 행을 넣는다.
-- 검색기는 이 표에 있는 버전만 쓴다 (행이 없으면 적재가 덜 끝난 것).
CREATE TABLE IF NOT EXISTS dense_index_versions (
    index_version text PRIMARY KEY,           -- tmp/retrieval/dense/<버전> 폴더 이름과 같다
    manifest jsonb NOT NULL,                  -- 그 폴더의 manifest.json (모델·청크 파일 해시 등)
    loaded_at timestamptz NOT NULL DEFAULT now()
);

-- 청크 하나당 벡터 하나. KURE 임베딩(1024차원, 길이 1로 정규화).
-- 청크 본문·문서 상태는 넣지 않는다 (지금처럼 청크 파일과 색인 폴더의 CSV에서 읽는다).
-- 2.4만 건이라 근사 인덱스(HNSW)는 만들지 않는다: 전수 비교라 NumPy 검색과 결과가 같다.
CREATE TABLE IF NOT EXISTS chunk_embeddings (
    index_version text NOT NULL,
    chunk_id text NOT NULL,
    embedding vector(1024) NOT NULL,
    PRIMARY KEY (index_version, chunk_id)
);

RESET ROLE;

-- 4. 확인: 확장 버전과 표 주인이 출력되면 성공
SELECT extversion AS pgvector_version FROM pg_extension WHERE extname = 'vector';
SELECT tablename, tableowner FROM pg_tables
WHERE tablename IN ('dense_index_versions', 'chunk_embeddings') ORDER BY tablename;
