-- =====================================================================
-- 005 RECO: derived data for the recommender. Everything here can be
-- rebuilt from catalog + library, so it is versioned by model and by a
-- hash of the input document (stale embeddings are detectable).
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS reco;

CREATE TABLE reco.embedding_model (
    model_id    text PRIMARY KEY,
    dimensions  integer NOT NULL,
    description text
);
INSERT INTO reco.embedding_model VALUES
  ('hashing-384', 384, 'Deterministic feature-hashing baseline (no ML model needed; dev/test)');

-- The exact text that is embedded and later retrieved as RAG context.
CREATE TABLE reco.work_document (
    work_id    bigint PRIMARY KEY REFERENCES catalog.work ON DELETE CASCADE,
    document   text NOT NULL,
    doc_sha256 char(64) NOT NULL,
    built_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reco.work_embedding (
    work_id    bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    model_id   text NOT NULL REFERENCES reco.embedding_model,
    doc_sha256 char(64) NOT NULL,           -- which document version was embedded
    embedding  vector(384) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (work_id, model_id)
);
CREATE INDEX work_embedding_hnsw ON reco.work_embedding USING hnsw (embedding vector_cosine_ops);

CREATE VIEW reco.v_stale_embedding AS
SELECT d.work_id, m.model_id
FROM reco.work_document d CROSS JOIN reco.embedding_model m
LEFT JOIN reco.work_embedding e ON e.work_id = d.work_id AND e.model_id = m.model_id
WHERE e.work_id IS NULL OR e.doc_sha256 <> d.doc_sha256;

-- Recommendations are stored with their evidence so they can be explained
-- and evaluated (feedback) later.
CREATE TABLE reco.recommendation (
    rec_id       bigserial PRIMARY KEY,
    user_id      bigint NOT NULL REFERENCES library.app_user ON DELETE CASCADE,
    work_id      bigint NOT NULL REFERENCES catalog.work,
    score        real NOT NULL,
    model_id     text NOT NULL REFERENCES reco.embedding_model,
    evidence     jsonb NOT NULL,   -- seed works + friend signals used
    explanation  text,             -- LLM-generated, grounded in evidence
    generated_at timestamptz NOT NULL DEFAULT now(),
    feedback     text CHECK (feedback IN ('liked','dismissed','added'))
);
CREATE INDEX ON reco.recommendation (user_id, generated_at DESC);
