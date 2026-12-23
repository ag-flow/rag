import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { extractionApi, readApiError } from "@/lib/extraction";
import type {
  FileUploadOptions,
  StrategyCreatePayload,
  StrategyPatchPayload,
} from "@/lib/extraction.types";
import { workspacesApi } from "@/lib/workspaces";
import type { Job } from "@/lib/workspaces.types";

const KEY = "extraction";
const JOB_POLL_MS = 2000;
const FINISHED: Job["status"][] = ["done", "skipped", "error"];

export function useExtractorCatalog() {
  return useQuery({ queryKey: [KEY, "catalog"], queryFn: extractionApi.catalog });
}

export function useExtractionStrategies(workspace: string | null) {
  return useQuery({
    queryKey: [KEY, "strategies", workspace],
    queryFn: () => extractionApi.strategies(workspace),
  });
}

export function useExtensionBindings(workspace: string | null) {
  return useQuery({
    queryKey: [KEY, "bindings", workspace],
    queryFn: () => extractionApi.bindings(workspace),
  });
}

export function useExtractionFailures(workspace: string | null) {
  return useQuery({
    queryKey: [KEY, "failures", workspace],
    queryFn: () => extractionApi.failures(workspace),
  });
}

/** Toute écriture peut changer l'état affiché des autres panneaux (extracteur
 * désactivé, stratégie surchargée…) : on relit donc l'ensemble. */
function useExtractionMutation<V, R>(mutationFn: (variables: V) => Promise<R>) {
  const client = useQueryClient();
  return useMutation<R, Error, V>({
    mutationFn,
    onSuccess: () => void client.invalidateQueries({ queryKey: [KEY] }),
  });
}

export function useSetExtractorEnabled() {
  return useExtractionMutation(({ slug, enabled }: { slug: string; enabled: boolean }) =>
    extractionApi.setEnabled(slug, enabled),
  );
}

export function useCreateExtractionStrategy(workspace: string | null) {
  return useExtractionMutation((payload: StrategyCreatePayload) =>
    extractionApi.createStrategy(workspace, payload),
  );
}

export function usePatchExtractionStrategy(workspace: string | null) {
  return useExtractionMutation(({ id, payload }: { id: string; payload: StrategyPatchPayload }) =>
    extractionApi.patchStrategy(workspace, id, payload),
  );
}

export function useDeleteExtractionStrategy(workspace: string | null) {
  return useExtractionMutation((id: string) => extractionApi.removeStrategy(workspace, id));
}

export function useBindExtension(workspace: string | null) {
  return useExtractionMutation(
    ({ extension, strategyId }: { extension: string; strategyId: string }) =>
      extractionApi.bind(workspace, extension, strategyId),
  );
}

export function useUnbindExtension(workspace: string | null) {
  return useExtractionMutation((extension: string) => extractionApi.unbind(workspace, extension));
}

export function useTryExtraction(workspace: string | null) {
  return useMutation({
    mutationFn: ({ file, strategySlug }: { file: File; strategySlug: string }) =>
      extractionApi.tryFile(workspace, file, strategySlug),
  });
}

export function useUploadFile(workspace: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, options }: { file: File; options: FileUploadOptions }) =>
      extractionApi.upload(workspace, file, options),
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: ["workspace", workspace, "jobs"], exact: true }),
  });
}

/** Suit un job jusqu'à sa fin, puis cesse d'interroger le serveur. */
export function useFollowedJob(workspace: string, jobId: string) {
  return useQuery({
    queryKey: ["workspace", workspace, "jobs", jobId, "follow"],
    queryFn: () => workspacesApi.getJob(workspace, jobId),
    refetchInterval: ({ state }) =>
      state.data && FINISHED.includes(state.data.status) ? false : JOB_POLL_MS,
  });
}

/** Traduit une erreur d'extraction ; à défaut de traduction, le message du serveur. */
export function useExtractionErrorText() {
  const { t } = useTranslation("extraction");
  const fromCode = useCallback(
    (code: string, message?: string): string =>
      t(`errors.${code}`, { defaultValue: message || t("errors.generic") }),
    [t],
  );
  const fromError = useCallback(
    (err: unknown): string => {
      const known = readApiError(err);
      return known ? fromCode(known.code, known.message) : t("errors.generic");
    },
    [fromCode, t],
  );
  return { fromCode, fromError };
}
