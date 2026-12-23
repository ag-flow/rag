import { useState } from "react";
import { useTranslation } from "react-i18next";
import { LoadingSpinner } from "@/components/LoadingSpinner";
import { useExtensionBindings, useExtractorCatalog } from "@/hooks/useExtraction";
import { isUsable } from "@/lib/extraction";
import { FileDepositRow, type FileDeposit } from "./FileDepositRow";
import { FileUploadForm } from "./FileUploadForm";

interface Props {
  name: string;
}

export function WorkspaceFilesTab({ name }: Props) {
  const { t } = useTranslation("extraction");
  const bindings = useExtensionBindings(name);
  const catalog = useExtractorCatalog();
  const [deposits, setDeposits] = useState<FileDeposit[]>([]);

  if (bindings.isLoading || catalog.isLoading) return <LoadingSpinner />;
  if (!bindings.data || !catalog.data) {
    return <p className="text-sm text-red-600">{t("load_error")}</p>;
  }
  const extensions = bindings.data.filter(isUsable).map((b) => b.extension);

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h3 className="text-sm font-semibold text-slate-900">{t("upload.title")}</h3>
        <p className="mt-1 text-sm text-slate-600">{t("upload.description")}</p>
      </div>
      {extensions.length === 0 ? (
        <p className="text-sm text-slate-500">{t("upload.no_format")}</p>
      ) : (
        <FileUploadForm
          workspace={name}
          extensions={extensions}
          catalog={catalog.data}
          onUploaded={(deposit) => setDeposits((previous) => [deposit, ...previous])}
        />
      )}
      {deposits.length > 0 && (
        <section aria-label={t("upload.deposits")}>
          <h4 className="mb-2 text-sm font-semibold text-slate-900">{t("upload.deposits")}</h4>
          <ul className="divide-y divide-slate-100 rounded-md border border-slate-200 bg-white">
            {deposits.map((deposit) => (
              <FileDepositRow key={deposit.jobId} workspace={name} deposit={deposit} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
