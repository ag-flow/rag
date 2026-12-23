import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Plus } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useExtractionStrategies } from "@/hooks/useExtraction";
import type { ExtractionStrategy, ExtractorOut } from "@/lib/extraction.types";
import { DeleteExtractionStrategyAlert } from "./DeleteExtractionStrategyAlert";
import { ExtractionStrategyDialog } from "./ExtractionStrategyDialog";
import { Panel } from "./Panel";

interface Props {
  workspace: string | null;
  extractors: ExtractorOut[];
}

type Editing = ExtractionStrategy | "new" | null;

export function StrategiesPanel({ workspace, extractors }: Props) {
  const { t } = useTranslation("extraction");
  const { data } = useExtractionStrategies(workspace);
  const [editing, setEditing] = useState<Editing>(null);
  const [toDelete, setToDelete] = useState<ExtractionStrategy | null>(null);
  const strategies = data ?? [];

  return (
    <Panel
      title={t("strategies.title")}
      description={t(workspace ? "strategies.workspace_help" : "strategies.global_help")}
      action={
        <Button onClick={() => setEditing("new")} disabled={extractors.length === 0}>
          <Plus className="mr-1 h-4 w-4" aria-hidden="true" />
          {t("strategies.add")}
        </Button>
      }
    >
      {strategies.length === 0 ? (
        <p className="text-sm text-slate-500">{t("strategies.empty")}</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("strategies.label")}</TableHead>
              <TableHead>{t("strategies.slug")}</TableHead>
              <TableHead>{t("strategies.extractor")}</TableHead>
              <TableHead>{t("strategies.origin")}</TableHead>
              <TableHead>{t("strategies.state")}</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {strategies.map((strategy) => (
              <StrategyRow
                key={strategy.id}
                strategy={strategy}
                // Une stratégie globale ne se modifie que depuis la portée globale.
                editable={(strategy.scope === "workspace") === (workspace !== null)}
                onEdit={() => setEditing(strategy)}
                onDelete={() => setToDelete(strategy)}
              />
            ))}
          </TableBody>
        </Table>
      )}
      {editing !== null && (
        <ExtractionStrategyDialog
          workspace={workspace}
          extractors={extractors}
          strategy={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
      {toDelete !== null && (
        <DeleteExtractionStrategyAlert
          workspace={workspace}
          strategy={toDelete}
          onClose={() => setToDelete(null)}
        />
      )}
    </Panel>
  );
}

interface RowProps {
  strategy: ExtractionStrategy;
  editable: boolean;
  onEdit: () => void;
  onDelete: () => void;
}

function StrategyRow({ strategy, editable, onEdit, onDelete }: RowProps) {
  const { t } = useTranslation("extraction");
  const state = strategy.enabled ? strategy.extractor_status : "strategy_disabled";

  return (
    <TableRow>
      <TableCell className="font-medium">{strategy.label}</TableCell>
      <TableCell className="font-mono text-xs text-slate-500">{strategy.slug}</TableCell>
      <TableCell>{strategy.extractor_slug}</TableCell>
      <TableCell>
        <Badge variant="outline">{t(`origin.${strategy.scope}`)}</Badge>
      </TableCell>
      <TableCell>
        <Badge variant={state === "available" ? "secondary" : "destructive"}>
          {t(`state.${state}`)}
        </Badge>
      </TableCell>
      <TableCell className="space-x-2 text-right">
        {editable && (
          <>
            <Button variant="outline" size="sm" onClick={onEdit}>
              {t("strategies.edit")}
            </Button>
            <Button variant="outline" size="sm" onClick={onDelete}>
              {t("strategies.delete")}
            </Button>
          </>
        )}
      </TableCell>
    </TableRow>
  );
}
