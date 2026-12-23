-- Migration 103 — stratégies et associations globales des extracteurs livrés
--
-- Sans elles, tout dépôt de fichier serait refusé jusqu'à une configuration
-- manuelle. ON CONFLICT DO NOTHING : une stratégie ou une association globale
-- déjà posée par un administrateur (possible depuis la 101) garde la priorité.
INSERT INTO extraction_strategies (label, slug, extractor_slug) VALUES
    ('docx',  'extract.docx',  'docx'),
    ('pptx',  'extract.pptx',  'pptx'),
    ('pdf',   'extract.pdf',   'pdf'),
    ('image', 'extract.image', 'image')
ON CONFLICT DO NOTHING;

INSERT INTO extraction_extension_bindings (extension, strategy_id)
SELECT d.extension, s.id
FROM (VALUES
    ('.docx', 'extract.docx', 'docx'),
    ('.pptx', 'extract.pptx', 'pptx'),
    ('.pdf',  'extract.pdf',  'pdf'),
    ('.png',  'extract.image', 'image'),
    ('.jpg',  'extract.image', 'image'),
    ('.jpeg', 'extract.image', 'image')
) AS d (extension, slug, extractor_slug)
-- extractor_slug : une stratégie homonyme déjà créée peut viser un autre plugin.
JOIN extraction_strategies s
    ON s.slug = d.slug AND s.workspace_id IS NULL AND s.extractor_slug = d.extractor_slug
ON CONFLICT DO NOTHING;
