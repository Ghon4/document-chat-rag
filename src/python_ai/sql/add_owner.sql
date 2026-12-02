-- Upgrade for a chunks table that was created before owners existed.
--
-- Every existing row becomes the default owner's. The unique key grows to
-- include the owner, so two owners can each have a file with the same name.
-- Run by the migrate command, and only when the owner column is missing; the
-- statements run in one transaction, so a failure leaves the table as it was.
-- Keep the default in step with DEFAULT_OWNER in db.py.

ALTER TABLE chunks ADD COLUMN owner text NOT NULL DEFAULT 'public';
ALTER TABLE chunks DROP CONSTRAINT IF EXISTS chunks_source_chunk_index_key;
ALTER TABLE chunks ADD CONSTRAINT chunks_owner_source_chunk_index_key
    UNIQUE (owner, source, chunk_index);
