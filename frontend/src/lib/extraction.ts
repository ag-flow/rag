import { api, ApiError } from "@/lib/api";
import type {
  ExtensionBinding,
  ExtractionFailure,
  ExtractionReport,
  ExtractionStrategy,
  ExtractionTrial,
  ExtractorCatalog,
  ExtractorOut,
  FileUploadOptions,
  StrategyCreatePayload,
  StrategyPatchPayload,
} from "@/lib/extraction.types";

const BASE = "/api/admin/extraction";

/** `workspace` null = portée globale. */
function url(path: string, workspace: string | null): string {
  return BASE + path + (workspace ? `?workspace=${encodeURIComponent(workspace)}` : "");
}

function toForm(file: File, fields: Record<string, string | boolean | undefined>): FormData {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value !== undefined && value !== "") form.append(key, String(value));
  }
  form.append("file", file);
  return form;
}

export const extractionApi = {
  catalog: () => api.get<ExtractorCatalog>(`${BASE}/extractors`),
  setEnabled: (slug: string, enabled: boolean) =>
    api.patch<ExtractorOut>(`${BASE}/extractors/${slug}`, { enabled }),

  strategies: (ws: string | null) => api.get<ExtractionStrategy[]>(url("/strategies", ws)),
  createStrategy: (ws: string | null, payload: StrategyCreatePayload) =>
    api.post<ExtractionStrategy>(url("/strategies", ws), payload),
  patchStrategy: (ws: string | null, id: string, payload: StrategyPatchPayload) =>
    api.patch<ExtractionStrategy>(url(`/strategies/${id}`, ws), payload),
  removeStrategy: (ws: string | null, id: string) => api.delete<void>(url(`/strategies/${id}`, ws)),

  bindings: (ws: string | null) => api.get<ExtensionBinding[]>(url("/extensions", ws)),
  bind: (ws: string | null, extension: string, strategyId: string) =>
    api.put<ExtensionBinding>(url(`/extensions/${extension}`, ws), { strategy_id: strategyId }),
  unbind: (ws: string | null, extension: string) =>
    api.delete<void>(url(`/extensions/${extension}`, ws)),

  tryFile: (ws: string | null, file: File, strategySlug?: string) =>
    api.postForm<ExtractionTrial>(
      url("/test", ws),
      toForm(file, { extractor_strategy: strategySlug }),
    ),
  failures: (ws: string | null) => api.get<ExtractionFailure[]>(url("/failures", ws)),

  upload: (ws: string, file: File, options: FileUploadOptions) =>
    api.postForm<{ job_id: string }>(
      `/api/admin/workspaces/${encodeURIComponent(ws)}/files`,
      toForm(file, options),
    ),
};

/** Extension en minuscules avec son point ; vide si le nom n'en a pas. */
export function fileExtension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot).toLowerCase() : "";
}

export function isUsable(binding: ExtensionBinding): boolean {
  return binding.strategy_enabled && binding.extractor_status === "available";
}

/** Bilan d'extraction d'un job, s'il en a un. */
export function readExtractionReport(
  params: Record<string, unknown> | null | undefined,
): ExtractionReport | null {
  const report = params?.extraction;
  return typeof report === "object" && report !== null ? (report as ExtractionReport) : null;
}

/** Code et message d'une erreur du domaine d'extraction (`detail: {error, message}`). */
export function readApiError(err: unknown): { code: string; message: string } | null {
  if (!(err instanceof ApiError)) return null;
  const detail = (err.body as { detail?: unknown } | null)?.detail;
  if (typeof detail !== "object" || detail === null || !("error" in detail)) return null;
  const { error, message } = detail as { error: unknown; message?: unknown };
  return { code: String(error), message: typeof message === "string" ? message : "" };
}
