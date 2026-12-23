import { useTranslation } from "react-i18next";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useExtractionErrorText, useExtractionFailures } from "@/hooks/useExtraction";
import { Panel } from "./Panel";

interface Props {
  workspace: string | null;
}

export function FailuresPanel({ workspace }: Props) {
  const { t } = useTranslation("extraction");
  const { fromCode } = useExtractionErrorText();
  const { data } = useExtractionFailures(workspace);
  const failures = data ?? [];

  return (
    <Panel title={t("failures.title")}>
      {failures.length === 0 ? (
        <p className="text-sm text-slate-500">{t("failures.empty")}</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("failures.date")}</TableHead>
              <TableHead>{t("failures.workspace")}</TableHead>
              <TableHead>{t("failures.file")}</TableHead>
              <TableHead>{t("failures.reason")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {failures.map((failure) => (
              <TableRow key={failure.job_id}>
                <TableCell className="text-xs text-slate-500">
                  {failure.finished_at ? new Date(failure.finished_at).toLocaleString() : "—"}
                </TableCell>
                <TableCell>{failure.workspace_name}</TableCell>
                <TableCell className="break-all font-mono text-xs">{failure.path}</TableCell>
                <TableCell className="text-sm">
                  {fromCode(failure.error, failure.message)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}
