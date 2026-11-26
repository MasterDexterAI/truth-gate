"""Create extensions, tables and indexes. Safe to run repeatedly.

Usage: uv run python scripts/init_db.py
Schema: docs/03-data-model-and-contracts.md
"""

import typer
from psycopg import Connection

from truth_gate.config import get_settings

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
  id             TEXT PRIMARY KEY,
  source_uri     TEXT NOT NULL,
  title          TEXT,
  file_type      TEXT NOT NULL,
  content_hash   TEXT NOT NULL,
  version        TEXT,
  effective_date DATE,
  ingested_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
  id              TEXT PRIMARY KEY,
  document_id     TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  strategy        TEXT NOT NULL,
  role            TEXT NOT NULL,
  parent_id       TEXT REFERENCES chunks(id) ON DELETE CASCADE,
  chunk_index     INT  NOT NULL,
  text            TEXT NOT NULL,
  token_count     INT  NOT NULL,
  page_start      INT,
  page_end        INT,
  section_path    TEXT,
  element_types   TEXT[] NOT NULL,
  is_retrievable  BOOLEAN NOT NULL,
  embedding       vector({dim}),
  metadata        JSONB NOT NULL DEFAULT '{{}}'
);

CREATE INDEX IF NOT EXISTS chunks_doc_idx ON chunks (document_id);
CREATE INDEX IF NOT EXISTS chunks_strategy_idx ON chunks (strategy, is_retrievable);

CREATE INDEX IF NOT EXISTS chunks_hnsw_fixed ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'fixed' AND is_retrievable;
CREATE INDEX IF NOT EXISTS chunks_hnsw_sliding ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'sliding' AND is_retrievable;
CREATE INDEX IF NOT EXISTS chunks_hnsw_pc ON chunks
  USING hnsw (embedding vector_cosine_ops) WHERE strategy = 'parent_child' AND is_retrievable;
"""

# ParadeDB pg_search. Check CREATE INDEX syntax for the installed version.
BM25_SQL = """
CREATE EXTENSION IF NOT EXISTS pg_search;
CREATE INDEX IF NOT EXISTS chunks_bm25 ON chunks
  USING bm25 (id, text, strategy, is_retrievable)
  WITH (key_field = 'id');
"""

def main() -> None:
    settings = get_settings()
    with Connection.connect(settings.database_url, autocommit=True) as conn:
        conn.execute(SCHEMA_SQL.format(dim=settings.embedding_dim))
        conn.execute(BM25_SQL)
        exts = [r[0] for r in conn.execute("SELECT extname FROM pg_extension ORDER BY 1")]
    print(f"Schema ready. Extensions: {', '.join(exts)}")


if __name__ == "__main__":
    typer.run(main)
