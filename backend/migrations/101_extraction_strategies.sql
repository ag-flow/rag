-- Migration 101 — stratégies d'extraction documentaire (epic f4093bcd, story e4c87121)
--
-- Domaine PARALLÈLE au chunking : aucune table chunking_* n'est touchée ni
-- réutilisée. Conventions reprises de 040/057/060 : workspace_id NULL = global,
-- surcharge par workspace, unicité par index partiels, binding par id.

-- 1. État d'activation des plugins installés -----------------------------------
-- Une ligne absente signifie « activé » : installer un plugin avec ragflow
-- suffit à le rendre utilisable. Pas de FK possible, le registre vit en code.
CREATE TABLE extractor_settings (
    extractor_slug TEXT PRIMARY KEY,
    enabled        BOOLEAN NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Catalogue de stratégies ---------------------------------------------------
-- Pas d'owner_id, à la différence des stratégies de chunking : l'epic ne prévoit
-- que les portées globale et workspace.
CREATE TABLE extraction_strategies (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id   UUID REFERENCES workspaces(id) ON DELETE CASCADE,  -- NULL = global
    label          TEXT NOT NULL,
    slug           TEXT NOT NULL,
    extractor_slug TEXT NOT NULL,
    params         JSONB NOT NULL DEFAULT '{}'::jsonb
                       CHECK (jsonb_typeof(params) = 'object'),
    enabled        BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX extraction_strategies_global_slug
    ON extraction_strategies (slug) WHERE workspace_id IS NULL;
CREATE UNIQUE INDEX extraction_strategies_ws_slug
    ON extraction_strategies (workspace_id, slug) WHERE workspace_id IS NOT NULL;

-- 3. Extension -> stratégie ----------------------------------------------------
-- Pas d'ON DELETE CASCADE vers la stratégie : la supprimer retirerait en silence
-- le routage des extensions qui l'utilisent. C'est cette FK qui porte la garde.
CREATE TABLE extraction_extension_bindings (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID REFERENCES workspaces(id) ON DELETE CASCADE,  -- NULL = global
    extension    TEXT NOT NULL CHECK (extension ~ '^\.[a-z0-9]{1,16}$'),
    strategy_id  UUID NOT NULL REFERENCES extraction_strategies(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX extraction_ext_bindings_global
    ON extraction_extension_bindings (extension) WHERE workspace_id IS NULL;
CREATE UNIQUE INDEX extraction_ext_bindings_ws
    ON extraction_extension_bindings (workspace_id, extension) WHERE workspace_id IS NOT NULL;
CREATE INDEX extraction_ext_bindings_strategy
    ON extraction_extension_bindings (strategy_id);
