// Miroir des schemas Pydantic backend (/api/admin/extraction).
export type ExtractionScope = "global" | "workspace";
export type ExtractorStatus = "available" | "disabled" | "not_installed";

/** Sous-ensemble de JSON Schema produit par les modèles de configuration. */
export type SchemaProperty = {
  type?: string;
  title?: string;
  description?: string;
  default?: unknown;
  minimum?: number;
  maximum?: number;
  enum?: string[];
};

export type ConfigSchema = { properties?: Record<string, SchemaProperty> };

export type ExtractorOut = {
  slug: string;
  label: string;
  version: string;
  extensions: string[];
  mime_types: string[];
  capabilities: string[];
  config_schema: ConfigSchema;
  enabled: boolean;
  healthy: boolean;
};

export type ExtractorCatalog = {
  extractors: ExtractorOut[];
  unavailable_modules: { module: string; reason: string }[];
  upload_max_bytes: number;
};

export type StrategyParams = Record<string, unknown>;

export type ExtractionStrategy = {
  id: string;
  scope: ExtractionScope;
  label: string;
  slug: string;
  extractor_slug: string;
  extractor_status: ExtractorStatus;
  params: StrategyParams;
  enabled: boolean;
  used_by_extensions: number;
};

export type StrategyCreatePayload = {
  label: string;
  extractor_slug: string;
  params: StrategyParams;
  enabled: boolean;
};

export type StrategyPatchPayload = Partial<Omit<StrategyCreatePayload, "extractor_slug">>;

export type ExtensionBinding = {
  extension: string;
  binding_scope: ExtractionScope;
  strategy_id: string;
  strategy_slug: string;
  strategy_scope: ExtractionScope;
  strategy_enabled: boolean;
  extractor_slug: string;
  extractor_status: ExtractorStatus;
};

/** Bilan d'extraction, porté par le job (`params.extraction`) ou par un essai. */
export type ExtractionReport = {
  status: "complete" | "partial" | "no_text" | "error";
  extractor?: string;
  extractor_version?: string;
  metadata?: Record<string, string | number | boolean | null>;
  notices?: { code: string; locations: number[] }[];
  error?: string;
  message?: string;
};

export type ExtractionTrial = {
  strategy_slug: string;
  strategy_origin: "explicit" | ExtractionScope;
  duration_ms: number;
  report: ExtractionReport;
  markdown: string;
  truncated: boolean;
};

export type ExtractionFailure = {
  job_id: string;
  workspace_name: string;
  path: string;
  finished_at: string | null;
  error: string;
  message: string;
};

export type FileUploadOptions = {
  path?: string;
  title?: string;
  extractor_strategy?: string;
  chunking_strategy?: string;
  force?: boolean;
};
