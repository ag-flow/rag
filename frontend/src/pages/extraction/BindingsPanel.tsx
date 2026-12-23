import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useBindExtension,
  useExtensionBindings,
  useExtractionErrorText,
  useExtractionStrategies,
  useUnbindExtension,
} from "@/hooks/useExtraction";
import { useToast } from "@/hooks/useToast";
import type { ExtensionBinding, ExtractionStrategy, ExtractorOut } from "@/lib/extraction.types";
import { Panel } from "./Panel";
import { compatibleStrategies } from "./strategies";

interface Props {
  workspace: string | null;
  extractors: ExtractorOut[];
}

/** Stratégie effective de chaque extension, et la portée d'où elle vient. */
export function BindingsPanel({ workspace, extractors }: Props) {
  const { t } = useTranslation("extraction");
  const { data: bindings } = useExtensionBindings(workspace);
  const { data: strategies } = useExtractionStrategies(workspace);
  const byExtension = new Map((bindings ?? []).map((b) => [b.extension, b]));
  const extensions = [
    ...new Set([...extractors.flatMap((e) => e.extensions), ...byExtension.keys()]),
  ].sort();

  return (
    <Panel
      title={t("bindings.title")}
      description={t(workspace ? "bindings.workspace_help" : "bindings.global_help")}
    >
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{t("bindings.extension")}</TableHead>
            <TableHead>{t("bindings.strategy")}</TableHead>
            <TableHead>{t("bindings.origin")}</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {extensions.map((extension) => (
            <BindingRow
              key={extension}
              workspace={workspace}
              extension={extension}
              binding={byExtension.get(extension)}
              strategies={compatibleStrategies(strategies ?? [], extractors, extension)}
            />
          ))}
        </TableBody>
      </Table>
    </Panel>
  );
}

interface RowProps {
  workspace: string | null;
  extension: string;
  binding: ExtensionBinding | undefined;
  strategies: ExtractionStrategy[];
}

function BindingRow({ workspace, extension, binding, strategies }: RowProps) {
  const { t } = useTranslation("extraction");
  const { toast } = useToast();
  const { fromError } = useExtractionErrorText();
  const bind = useBindExtension(workspace);
  const unbind = useUnbindExtension(workspace);
  const onError = (err: Error) => toast({ title: fromError(err), variant: "destructive" });
  const isOwn = binding?.binding_scope === (workspace ? "workspace" : "global");
  // Association globale vers une stratégie que le workspace redéfinit.
  const overridden = binding?.binding_scope === "global" && binding.strategy_scope === "workspace";

  return (
    <TableRow>
      <TableCell className="font-mono text-sm">{extension}</TableCell>
      <TableCell>
        <Select
          value={binding?.strategy_id ?? ""}
          onValueChange={(strategyId) => bind.mutate({ extension, strategyId }, { onError })}
          disabled={bind.isPending || strategies.length === 0}
        >
          <SelectTrigger aria-label={t("bindings.strategy_for", { extension })}>
            <SelectValue placeholder={binding?.strategy_slug ?? t("bindings.none")} />
          </SelectTrigger>
          <SelectContent>
            {strategies.map((strategy) => (
              <SelectItem key={strategy.id} value={strategy.id}>
                {strategy.label} ({t(`origin.${strategy.scope}`)})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </TableCell>
      <TableCell className="space-x-1">
        {binding && <Badge variant="outline">{t(`origin.${binding.binding_scope}`)}</Badge>}
        {overridden && <Badge variant="outline">{t("bindings.overridden")}</Badge>}
      </TableCell>
      <TableCell className="text-right">
        {isOwn && (
          <Button
            variant="outline"
            size="sm"
            disabled={unbind.isPending}
            aria-label={t("bindings.remove_for", { extension })}
            onClick={() => unbind.mutate(extension, { onError })}
          >
            {t(workspace ? "bindings.restore" : "bindings.remove")}
          </Button>
        )}
      </TableCell>
    </TableRow>
  );
}
