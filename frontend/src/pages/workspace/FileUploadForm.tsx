import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { FileDropZone } from "@/components/FileDropZone";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { useChunkingStrategies } from "@/hooks/useChunkingStrategies";
import {
  useExtractionErrorText,
  useExtractionStrategies,
  useUploadFile,
} from "@/hooks/useExtraction";
import { fileExtension } from "@/lib/extraction";
import type { ExtractorCatalog } from "@/lib/extraction.types";
import { selectableStrategies } from "@/pages/extraction/strategies";
import { StrategySelect } from "@/pages/extraction/StrategySelect";
import type { FileDeposit } from "./FileDepositRow";

const BYTES_PER_MB = 1024 * 1024;

interface Props {
  workspace: string;
  extensions: string[];
  catalog: ExtractorCatalog;
  onUploaded: (deposit: FileDeposit) => void;
}

export function FileUploadForm({ workspace, extensions, catalog, onUploaded }: Props) {
  const { t } = useTranslation("extraction");
  const upload = useUploadFile(workspace);
  const { fromCode, fromError } = useExtractionErrorText();
  const strategies = useExtractionStrategies(workspace);
  const chunking = useChunkingStrategies();
  const [file, setFile] = useState<File | null>(null);
  const [path, setPath] = useState("");
  const [extractor, setExtractor] = useState("");
  const [chunker, setChunker] = useState("");
  const [force, setForce] = useState(false);

  const extension = file ? fileExtension(file.name) : "";
  const options = selectableStrategies(strategies.data ?? [], catalog.extractors, extension);
  const problem = findProblem();
  const failure = problem ?? (upload.isError ? fromError(upload.error) : null);

  // Confort seulement : le serveur refait tous ces contrôles.
  function findProblem(): string | null {
    if (!file) return null;
    if (file.size === 0) return fromCode("file_empty");
    if (file.size > catalog.upload_max_bytes) return fromCode("file_too_large");
    if (!extensions.includes(extension) && options.length === 0) {
      return fromCode("no_extraction_strategy");
    }
    return null;
  }

  function selectFile(next: File) {
    setFile(next);
    // Une stratégie choisie pour un autre format ne conviendrait plus.
    setExtractor("");
    upload.reset();
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!file || problem) return;
    const fields = { path, extractor_strategy: extractor, chunking_strategy: chunker, force };
    upload.mutate(
      { file, options: fields },
      {
        onSuccess: ({ job_id }) => {
          onUploaded({ jobId: job_id, fileName: file.name });
          setFile(null);
          setPath("");
          setExtractor("");
        },
      },
    );
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <FileDropZone
        label={t("upload.drop")}
        hint={t("upload.hint", {
          formats: extensions.join(", "),
          size: Math.floor(catalog.upload_max_bytes / BYTES_PER_MB),
        })}
        accept={extensions}
        file={file}
        onSelect={selectFile}
      />
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="upload-path">{t("upload.path")}</Label>
          <Input
            id="upload-path"
            value={path}
            onChange={(event) => setPath(event.target.value)}
            placeholder={file?.name ?? t("upload.path_placeholder")}
          />
        </div>
        <StrategySelect
          label={t("upload.extractor_strategy")}
          value={extractor}
          onChange={setExtractor}
          emptyLabel={t("upload.automatic")}
          options={options}
          disabled={!file}
        />
        <StrategySelect
          label={t("upload.chunking_strategy")}
          value={chunker}
          onChange={setChunker}
          emptyLabel={t("upload.automatic")}
          options={(chunking.data ?? []).map((s) => ({ value: s.slug, label: s.label }))}
        />
        <div className="flex items-center gap-2 self-end pb-2">
          <Switch id="upload-force" checked={force} onCheckedChange={setForce} />
          <Label htmlFor="upload-force">{t("upload.force")}</Label>
        </div>
      </div>
      {failure && (
        <p role="alert" className="text-sm text-red-700">
          {failure}
        </p>
      )}
      <Button type="submit" disabled={!file || problem !== null || upload.isPending}>
        {upload.isPending ? t("upload.sending") : t("upload.submit")}
      </Button>
    </form>
  );
}
