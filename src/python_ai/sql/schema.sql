-- Chunks of the corpus documents, with their embeddings.
--
-- Assumes the vector extension is enabled (CREATE EXTENSION IF NOT EXISTS vector;).
-- The vector size is not written here by hand: the migrate command asks the
-- embedding model for one real vector and fills in its length.
--
-- content_hash is the hash of the whole source file, repeated on every chunk of
-- that file. Ingest compares it with the file on disk to see what changed.

CREATE TABLE IF NOT EXISTS chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    chunk_index integer NOT NULL,
    content text NOT NULL,
    content_hash text NOT NULL,
    embedding vector({{dimension}}) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, chunk_index)
);
