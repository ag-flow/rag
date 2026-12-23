import { useState } from "react";
import { useTranslation } from "react-i18next";
import { ExtractionReportView } from "@/components/ExtractionReportView";
import { FileDropZone } from "@/components/FileDropZone";
import { Button } from "@/components/ui/button";
import {
  useExtractionErrorText,
  useExtractionStrategies,
  useTryExtraction,
} from "@/hooks/useExtraction";
import { fileExtension } from "@/lib/extraction";
import type { ExtractorCatalog } from "@/lib/extraction.types";
import { Panel } from "./Panel";
import { selectableStrategies } from "./strategies";
import { StrategySelect } from "./StrategySelect";

interface Props {
  workspace: string | null;
  catalog: ExtractorCatalog;
}

export function TrialPanel({ workspace, catalog }: Props) {
  const { t } = useTranslation("extraction");
  const { fromCode, fromError } = useExtractionErrorText();
  const { data: strategies } = useExtractionStrategies(workspace);
  const trial = useTryExtraction(workspace);
  const [file, setFile] = useState<File | null>(null);
  const [strategy, setStrategy] = useState("");
  const extension = file ? fileExtension(file.name) : "";
  const tooLarge = file !== null && file.size > catalog.upload_max_bytes;
  const failure = tooLarge
    ? fromCode("file_too_large")
    : trial.isError
      ? fromError(trial.error)
      : null;

  return (
    <Panel title={t("trial.title")} description={t("trial.description")}>
      <div className="max-w-xl space-y-3">
        <FileDropZone
          label={t("upload.drop")}
          accept={catalog.extractors.flatMap((e) => e.extensions)}
          file={file}
          onSelect={(next) => {
            setFile(next);
            setStrategy("");
            trial.reset();
          }}
        />
        <StrategySelect
          label={t("trial.strategy")}
          value={strategy}
          onChange={setStrategy}
          emptyLabel={t("trial.automatic")}
          options={selectableStrategies(strategies ?? [], catalog.extractors, extension)}
          disabled={!file}
        />
        <Button
          disabled={!file || tooLarge || trial.isPending}
          onClick={() => file && trial.mutate({ file, strategySlug: strategy })}
        >
          {t(trial.isPending ? "trial.running" : "trial.run")}
        </Button>
      </div>
      {failure && (
        <p role="alert" className="text-sm text-red-700">
          {failure}
        </p>
      )}
      {trial.data && (
        <div className="space-y-2">
          <p className="text-sm text-slate-600">
            {t("trial.applied", {
              slug: trial.data.strategy_slug,
              origin: t(`origin.${trial.data.strategy_origin}`),
              duration: trial.data.duration_ms,
            })}
          </p>
          <ExtractionReportView report={trial.data.report} />
          {trial.data.markdown && (
            <pre
              aria-label={t("trial.markdown")}
              className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-slate-50 p-3 text-xs"
            >
              {trial.data.markdown}
            </pre>
          )}
          {trial.data.truncated && <p className="text-xs text-slate-500">{t("trial.truncated")}</p>}
        </div>
      )}
    </Panel>
  );
}
