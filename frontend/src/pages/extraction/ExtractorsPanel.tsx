import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useExtractionErrorText, useSetExtractorEnabled } from "@/hooks/useExtraction";
import { useToast } from "@/hooks/useToast";
import type { ExtractorCatalog, ExtractorOut } from "@/lib/extraction.types";
import { Panel } from "./Panel";

interface Props {
  catalog: ExtractorCatalog;
}

export function ExtractorsPanel({ catalog }: Props) {
  const { t } = useTranslation("extraction");

  return (
    <Panel title={t("extractors.title")} description={t("extractors.description")}>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("extractors.name")}</TableHead>
            <TableHead>{t("extractors.version")}</TableHead>
            <TableHead>{t("extractors.extensions")}</TableHead>
            <TableHead>{t("extractors.capabilities")}</TableHead>
            <TableHead>{t("extractors.health")}</TableHead>
            <TableHead>{t("extractors.enabled")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {catalog.extractors.map((extractor) => (
            <ExtractorRow key={extractor.slug} extractor={extractor} />
          ))}
        </TableBody>
      </Table>
      {catalog.unavailable_modules.map(({ module, reason }) => (
        <p key={module} role="alert" className="text-sm text-red-700">
          {t("extractors.unavailable", { module, reason })}
        </p>
      ))}
    </Panel>
  );
}

function ExtractorRow({ extractor }: { extractor: ExtractorOut }) {
  const { t } = useTranslation("extraction");
  const { toast } = useToast();
  const { fromError } = useExtractionErrorText();
  const setEnabled = useSetExtractorEnabled();

  return (
    <TableRow>
      <TableCell className="font-medium">
        {t(`extractors.labels.${extractor.slug}`, { defaultValue: extractor.label })}
      </TableCell>
      <TableCell className="font-mono text-xs text-slate-500">{extractor.version}</TableCell>
      <TableCell className="font-mono text-xs">{extractor.extensions.join(" ")}</TableCell>
      <TableCell className="text-sm text-slate-600">
        {extractor.capabilities.map((c) => t(`capabilities.${c}`, { defaultValue: c })).join(", ")}
      </TableCell>
      <TableCell>
        <Badge variant={extractor.healthy ? "secondary" : "destructive"}>
          {t(extractor.healthy ? "extractors.healthy" : "extractors.unhealthy")}
        </Badge>
      </TableCell>
      <TableCell>
        <Switch
          aria-label={t("extractors.toggle", { slug: extractor.slug })}
          checked={extractor.enabled}
          disabled={setEnabled.isPending}
          onCheckedChange={(enabled) =>
            setEnabled.mutate(
              { slug: extractor.slug, enabled },
              { onError: (err) => toast({ title: fromError(err), variant: "destructive" }) },
            )
          }
        />
      </TableCell>
    </TableRow>
  );
}
