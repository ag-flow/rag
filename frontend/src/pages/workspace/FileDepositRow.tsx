import { useTranslation } from "react-i18next";
import { Loader2 } from "lucide-react";
import { ExtractionReportView } from "@/components/ExtractionReportView";
import { Badge } from "@/components/ui/badge";
import { useFollowedJob } from "@/hooks/useExtraction";
import { readExtractionReport } from "@/lib/extraction";

export interface FileDeposit {
  jobId: string;
  fileName: string;
}

interface Props {
  workspace: string;
  deposit: FileDeposit;
}

export function FileDepositRow({ workspace, deposit }: Props) {
  const { t } = useTranslation("extraction");
  const { data: job, isError } = useFollowedJob(workspace, deposit.jobId);
  const status = job?.status ?? "pending";
  const report = readExtractionReport(job?.params);
  const running = status === "pending" || status === "running";

  return (
    <li className="space-y-2 px-3 py-2">
      <div className="flex items-center gap-3 text-sm">
        <span className="min-w-0 flex-1 truncate font-medium text-slate-900">
          {deposit.fileName}
        </span>
        <span role="status" className="flex items-center gap-2">
          {running && (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-slate-500" aria-hidden="true" />
          )}
          <Badge variant={status === "error" ? "destructive" : "secondary"}>
            {t(`upload.status.${status}`)}
          </Badge>
        </span>
      </div>
      {isError && <p className="text-xs text-red-700">{t("upload.follow_error")}</p>}
      {report && <ExtractionReportView report={report} />}
      {status === "error" && report?.status !== "error" && (
        <p role="alert" className="text-xs text-red-700">
          {job?.error_message}
        </p>
      )}
    </li>
  );
}
