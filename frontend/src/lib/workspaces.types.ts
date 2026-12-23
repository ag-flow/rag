// 8 types TS miroirs des schemas Pydantic backend
// (cf. backend/src/rag/schemas/admin.py)

export type IndexerSpec = {
  provider: string;
  model: string;
  api_key_ref: string | null;
  base_url: string | null;
  /** Limites de débit copiées de l'endpoint — null = règle désactivée. */
  rpm_limit?: number | null;
  tpm_limit?: number | null;
};

export type Workspace = {
  id: string;
  name: string;
  /** Endpoint d'origine — null = créé avant le lien (refresh indisponible). */
  endpoint_id: string | null;
  label: string;
  description: string;
  indexer: IndexerSpec;
  sources_count: number;
  documents_count: number;
  last_indexed_at: string | null;
  created_at: string;
};

export type RerankSpec = {
  provider: string;
  model: string;
  api_key_ref: string | null;
  base_url: string | null;
  top_k_pre_rerank: number;
};

export type WorkspaceCreate = {
  name: string;
  endpoint_id: string;
  label: string;
  description: string;
};

export type WorkspaceCreateResponse = {
  id: string;
  name: string;
  label: string;
  description: string;
  created_at: string;
};

export type WorkspacePatchRequest = {
  indexer?: { api_key_ref: string };
  rerank?: { api_key_ref: string };
};

export type SourceConfig = {
  url: string;
  branch: string;
  auth_ref: string | null;
  include: string[];
  exclude: string[];
};

export type Source = {
  id: string;
  name: string | null;
  type: "git";
  config: SourceConfig;
  last_indexed_at: string | null;
  created_at: string;
  branch_warning?: string | null;
  webhook_enabled: boolean;
};

type SourceConfigInput = {
  url: string;
  branch?: string;
  include: string[];
  exclude: string[];
};

export type SourceCreateRequest = {
  name: string;
  type: "git";
  git_provider?: string;
  auth_type: "token" | "ssh";
  auth_ref?: string;
  ssh_key_ref?: string;
  ssh_username?: string;
  config: SourceConfigInput;
};

export type SourceUpdateRequest = {
  git_provider?: string;
  auth_type?: "token" | "ssh";
  auth_ref?: string;
  ssh_key_ref?: string;
  ssh_username?: string;
  config: SourceConfigInput;
};

export type JobSource = "rest_api" | "webhook" | "git" | "admin";

export type Job = {
  id: string;
  triggered_by:
    | "webhook"
    | "manual"
    | "push"
    | "file"
    | "schedule"
    | "reindex_indexer_change"
    | "reindex_chunking_change"
    | "reindex_document"
    | "delete"
    | "rebuild_lexical_index";
  source: JobSource;
  path: string | null;
  /** Instantané des paramètres de la demande (push/reindex) ; null pour git/admin. */
  params: Record<string, unknown> | null;
  // 'rejected' = demande d'ingestion refusée (aucun job) — cf. journal des rejets.
  status: "pending" | "running" | "done" | "skipped" | "error" | "rejected";
  files_changed: number;
  files_skipped: number;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
};

export type JobFileEntry = {
  path: string;
  change_type: "added" | "modified" | "deleted";
};

export type JobFilesResponse = {
  files: JobFileEntry[];
  total: number;
  limit: number;
};

export type DetectBranchesResponse = {
  branches: string[];
  default: string | null;
};

export type IndexKeyStrategy = "replace" | "append";
export type IndexKeyUpdatedBy = "ui" | "strategy_file";

export type PathStrategyEntry = {
  path: string;
  strategy: IndexKeyStrategy;
  updated_by: IndexKeyUpdatedBy;
  chunk_count: number;
  version_count: number;
  last_indexed_at: string | null;
  content_hash: string | null;
  indexer_used: string | null;
  indexed_at: string | null;
  source_url: string | null;
};

export type IndexKeysResponse = {
  paths: PathStrategyEntry[];
  total: number;
};

export type ChunkEntry = {
  chunk_index: number;
  content: string;
  metadata: Record<string, unknown>;
  indexed_at: string;
};

export type VersionGroup = {
  indexed_at: string;
  chunks: ChunkEntry[];
};

export type PathDetailResponse = {
  path: string;
  strategy: IndexKeyStrategy;
  updated_by: IndexKeyUpdatedBy;
  versions: VersionGroup[];
};

export type StrategyPatchRequest = {
  strategy: IndexKeyStrategy;
};

export type EmbedChunkEntry = {
  chunk_index: number;
  embed_text: string;
  metadata: Record<string, unknown>;
};

export type SectionEntry = {
  section_index: number;
  section_key: string;
  content: string;
  metadata: Record<string, unknown>;
  chunks: EmbedChunkEntry[];
};

export type DocumentViewResponse = {
  path: string;
  sections: SectionEntry[];
  is_legacy: boolean;
};
