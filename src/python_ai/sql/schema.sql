-- Chunks of the corpus documents, with their embeddings.
--
-- Assumes the vector extension is enabled (CREATE EXTENSION IF NOT EXISTS vector;).
-- The vector size is not written here by hand: the migrate command asks the
-- embedding model for one real vector and fills in its length.
--
-- content_hash is the hash of the whole source file, repeated on every chunk of
-- that file. Ingest compares it with the file on disk to see what changed.
--
-- owner says whose chunk it is. It is plain text, not a reference to an accounts
-- table. Every search filters on it. The default is the owner the command line
-- uses when none is given; keep it in step with DEFAULT_OWNER in db.py.
-- Tables created before owners existed are upgraded by add_owner.sql.

CREATE TABLE IF NOT EXISTS chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL DEFAULT 'public',
    source text NOT NULL,
    chunk_index integer NOT NULL,
    content text NOT NULL,
    content_hash text NOT NULL,
    embedding vector({{dimension}}) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner, source, chunk_index)
);
