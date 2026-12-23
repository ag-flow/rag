import { ApiError } from "@/lib/api";
import type {
  ExtensionBinding,
  ExtractionStrategy,
  ExtractorCatalog,
  ExtractorOut,
} from "@/lib/extraction.types";

const BASE_EXTRACTOR = { version: "1.0.0", mime_types: [], enabled: true, healthy: true };

export const DOCX: ExtractorOut = {
  ...BASE_EXTRACTOR,
  slug: "docx",
  label: "Word",
  extensions: [".docx"],
  capabilities: ["headings"],
  config_schema: {
    properties: { include_notes: { type: "boolean", title: "Include Notes", default: true } },
  },
};

export const PDF: ExtractorOut = {
  ...BASE_EXTRACTOR,
  slug: "pdf",
  label: "PDF",
  extensions: [".pdf"],
  capabilities: ["pages"],
  config_schema: {
    properties: { min_page_chars: { type: "integer", default: 20, minimum: 0, maximum: 1000 } },
  },
};

export const CATALOG: ExtractorCatalog = {
  extractors: [DOCX, PDF],
  unavailable_modules: [],
  upload_max_bytes: 2 * 1024 * 1024,
};

export function makeStrategy(overrides: Partial<ExtractionStrategy> = {}): ExtractionStrategy {
  return {
    id: "s-docx",
    scope: "global",
    label: "Word standard",
    slug: "extract.docx",
    extractor_slug: "docx",
    extractor_status: "available",
    params: {},
    enabled: true,
    used_by_extensions: 0,
    ...overrides,
  };
}

export function makeBinding(overrides: Partial<ExtensionBinding> = {}): ExtensionBinding {
  return {
    extension: ".docx",
    binding_scope: "global",
    strategy_id: "s-docx",
    strategy_slug: "extract.docx",
    strategy_scope: "global",
    strategy_enabled: true,
    extractor_slug: "docx",
    extractor_status: "available",
    ...overrides,
  };
}

export function domainError(status: number, code: string): ApiError {
  return new ApiError(status, { detail: { error: code, message: "technique" } });
}
