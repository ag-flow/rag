import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { useExtractionErrorText } from "@/hooks/useExtraction";
import type { ExtractionReport } from "@/lib/extraction.types";

interface Props {
  report: ExtractionReport;
}

/** Bilan d'une extraction : ce qui a été lu, et ce qui ne l'a pas été. */
export function ExtractionReportView({ report }: Props) {
  const { t } = useTranslation("extraction");
  const { fromCode } = useExtractionErrorText();

  if (report.status === "error") {
    return (
      <p role="alert" className="text-xs text-red-700">
        {fromCode(report.error ?? "extraction_failed", report.message)}
      </p>
    );
  }

  const metadata = Object.entries(report.metadata ?? {}).filter(([, value]) => value !== null);
  return (
    <div className="space-y-1 text-xs text-slate-600">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={report.status === "complete" ? "secondary" : "outline"}>
          {t(`report.status.${report.status}`)}
        </Badge>
        <span className="font-mono">
          {report.extractor} {report.extractor_version}
        </span>
      </div>
      {report.status === "no_text" && <p>{t("report.no_text_help")}</p>}
      {(report.notices ?? []).map((notice) => (
        <p key={notice.code} className="text-amber-700">
          {t(`report.notices.${notice.code}`, { defaultValue: notice.code })}
          {notice.locations.length > 0 &&
            ` ${t("report.locations", { list: notice.locations.join(", ") })}`}
        </p>
      ))}
      {metadata.length > 0 && (
        <p className="text-slate-500">
          {metadata
            .map(([key, value]) => `${t(`metadata.${key}`, { defaultValue: key })} : ${value}`)
            .join(" · ")}
        </p>
      )}
    </div>
  );
}
