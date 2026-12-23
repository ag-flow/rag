import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import {
  useCreateExtractionStrategy,
  useExtractionErrorText,
  usePatchExtractionStrategy,
} from "@/hooks/useExtraction";
import { useToast } from "@/hooks/useToast";
import type { ExtractionStrategy, ExtractorOut, StrategyParams } from "@/lib/extraction.types";
import { SchemaFields } from "./SchemaFields";

interface Props {
  workspace: string | null;
  extractors: ExtractorOut[];
  /** null = création. */
  strategy: ExtractionStrategy | null;
  onClose: () => void;
}

export function ExtractionStrategyDialog({ workspace, extractors, strategy, onClose }: Props) {
  const { t } = useTranslation("extraction");
  const { toast } = useToast();
  const { fromError } = useExtractionErrorText();
  const create = useCreateExtractionStrategy(workspace);
  const patch = usePatchExtractionStrategy(workspace);
  const [label, setLabel] = useState(strategy?.label ?? "");
  const [slug, setSlug] = useState(strategy?.extractor_slug ?? extractors[0]?.slug ?? "");
  const [enabled, setEnabled] = useState(strategy?.enabled ?? true);
  const [params, setParams] = useState<StrategyParams>(strategy?.params ?? {});

  const extractor = extractors.find((e) => e.slug === slug);
  const error = create.error ?? patch.error;
  const pending = create.isPending || patch.isPending;

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const onSuccess = () => {
      toast({ title: t("strategies.saved") });
      onClose();
    };
    const payload = { label: label.trim(), params, enabled };
    if (strategy) patch.mutate({ id: strategy.id, payload }, { onSuccess });
    else create.mutate({ ...payload, extractor_slug: slug }, { onSuccess });
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-[520px]">
        <DialogHeader>
          <DialogTitle>{t(strategy ? "form.edit_title" : "form.create_title")}</DialogTitle>
          <DialogDescription>{t("form.description")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="strategy-label">{t("strategies.label")}</Label>
            <Input
              id="strategy-label"
              value={label}
              maxLength={128}
              onChange={(event) => setLabel(event.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label>{t("strategies.extractor")}</Label>
            <Select
              value={slug}
              disabled={strategy !== null}
              onValueChange={(next) => {
                setSlug(next);
                // Les réglages d'un extracteur n'ont pas de sens pour un autre.
                setParams({});
              }}
            >
              <SelectTrigger aria-label={t("strategies.extractor")}>
                <SelectValue placeholder={slug} />
              </SelectTrigger>
              <SelectContent>
                {extractors.map((e) => (
                  <SelectItem key={e.slug} value={e.slug}>
                    {t(`extractors.labels.${e.slug}`, { defaultValue: e.label })}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          {extractor && (
            <SchemaFields
              extractorSlug={extractor.slug}
              schema={extractor.config_schema}
              values={params}
              onChange={setParams}
            />
          )}
          <div className="flex items-center gap-2">
            <Switch id="strategy-enabled" checked={enabled} onCheckedChange={setEnabled} />
            <Label htmlFor="strategy-enabled">{t("form.enabled")}</Label>
          </div>
          {error && (
            <p role="alert" className="text-sm text-red-700">
              {fromError(error)}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              {t("cancel")}
            </Button>
            <Button type="submit" disabled={!label.trim() || !slug || pending}>
              {t("form.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
