-- Migration 102 — ingestion de fichiers binaires (epic f4093bcd, story 98defc54)
--
-- Le fichier d'origine est une entrée TEMPORAIRE du job : la ligne est supprimée
-- à la fin du traitement, et avec le job s'il disparaît avant. Seul le texte
-- extrait est conservé, comme pour un document poussé.
--
-- En base plutôt que sur disque : le job et son fichier sont créés dans la même
-- transaction, donc jamais l'un sans l'autre, y compris après un crash.
CREATE TABLE file_job_payloads (
    job_id                 UUID PRIMARY KEY REFERENCES index_jobs(id) ON DELETE CASCADE,
    path                   TEXT NOT NULL,
    file_name              TEXT NOT NULL,
    extension              TEXT NOT NULL,
    content                BYTEA NOT NULL,
    title                  TEXT,
    -- Liées par id à l'acceptation, sans FK comme push_job_payloads.strategy_id :
    -- un job en attente ne doit pas empêcher un admin de supprimer une stratégie,
    -- le job échoue alors explicitement.
    extraction_strategy_id UUID NOT NULL,
    chunking_strategy_id   UUID,
    force                  BOOLEAN NOT NULL DEFAULT FALSE,
    source_url             TEXT,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Ces formats sont déjà compressés : recompresser coûterait sans rien gagner.
ALTER TABLE file_job_payloads ALTER COLUMN content SET STORAGE EXTERNAL;

ALTER TABLE index_jobs DROP CONSTRAINT index_jobs_triggered_by_check;
ALTER TABLE index_jobs ADD CONSTRAINT index_jobs_triggered_by_check
    CHECK (triggered_by IN (
        'webhook', 'manual', 'push', 'schedule',
        'reindex_indexer_change', 'reindex_chunking_change', 'reindex_document',
        'delete', 'rebuild_lexical_index', 'file'
    ));
