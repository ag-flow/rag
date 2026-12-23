-- Migration workspace 007 — vecteurs déjà calculés d'un document non terminé
--
-- Un document n'entre dans `embeddings` qu'une fois TOUS ses chunks vectorisés
-- (jamais de document à moitié cherchable). Sans cette table, une panne du
-- service de vectorisation au dernier chunk jette le travail des précédents, et
-- un gros document peut ne jamais aboutir. Les lignes d'un path sont purgées dès
-- que le document est indexé ou supprimé.
--
-- Le type est copié de `embeddings` : la dimension dépend du workspace, et une
-- colonne sans dimension accepterait des vecteurs que `embeddings` refuserait
-- ensuite à chaque reprise.
CREATE TABLE partial_vectors AS
    SELECT path, embedding FROM embeddings WITH NO DATA;

ALTER TABLE partial_vectors
    ALTER COLUMN path SET NOT NULL,
    ALTER COLUMN embedding SET NOT NULL,
    ADD COLUMN indexer    TEXT NOT NULL,
    ADD COLUMN chunk_hash TEXT NOT NULL,
    ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD PRIMARY KEY (path, indexer, chunk_hash);
