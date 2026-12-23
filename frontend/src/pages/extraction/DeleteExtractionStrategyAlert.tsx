import { useTranslation } from "react-i18next";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { useDeleteExtractionStrategy, useExtractionErrorText } from "@/hooks/useExtraction";
import { useToast } from "@/hooks/useToast";
import type { ExtractionStrategy } from "@/lib/extraction.types";

interface Props {
  workspace: string | null;
  strategy: ExtractionStrategy;
  onClose: () => void;
}

export function DeleteExtractionStrategyAlert({ workspace, strategy, onClose }: Props) {
  const { t } = useTranslation("extraction");
  const { toast } = useToast();
  const { fromError } = useExtractionErrorText();
  const remove = useDeleteExtractionStrategy(workspace);
  const inUse = strategy.used_by_extensions > 0;

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{t("delete.title", { label: strategy.label })}</AlertDialogTitle>
          <AlertDialogDescription>
            {inUse
              ? t("delete.in_use", { count: strategy.used_by_extensions })
              : t("delete.description")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("cancel")}</AlertDialogCancel>
          <AlertDialogAction
            className="bg-red-600 hover:bg-red-700"
            disabled={inUse || remove.isPending}
            onClick={() =>
              remove.mutate(strategy.id, {
                onSuccess: () => toast({ title: t("delete.done") }),
                onError: (err) => toast({ title: fromError(err), variant: "destructive" }),
              })
            }
          >
            {t("strategies.delete")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
