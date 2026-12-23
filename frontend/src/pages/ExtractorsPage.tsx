import { useState } from "react";
import { useTranslation } from "react-i18next";
import { LoadingSpinner } from "@/components/LoadingSpinner";
import { useExtractorCatalog } from "@/hooks/useExtraction";
import { useWorkspaces } from "@/hooks/useWorkspaces";
import { BindingsPanel } from "@/pages/extraction/BindingsPanel";
import { ExtractorsPanel } from "@/pages/extraction/ExtractorsPanel";
import { FailuresPanel } from "@/pages/extraction/FailuresPanel";
import { StrategiesPanel } from "@/pages/extraction/StrategiesPanel";
import { StrategySelect } from "@/pages/extraction/StrategySelect";
import { TrialPanel } from "@/pages/extraction/TrialPanel";

/** Administration → Extracteurs. Le choix de portée vaut pour toute la page ;
 * seule l'activation d'un extracteur est toujours globale. */
export function ExtractorsPage() {
  const { t } = useTranslation("extraction");
  const { data: catalog, isLoading } = useExtractorCatalog();
  const { data: workspaces } = useWorkspaces();
  const [scope, setScope] = useState("");
  const workspace = scope || null;

  if (isLoading) return <LoadingSpinner />;
  if (!catalog) return <p className="text-sm text-red-600">{t("load_error")}</p>;

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">{t("page.title")}</h1>
        <p className="mt-1 text-sm text-slate-500">{t("page.description")}</p>
      </div>
      <ExtractorsPanel catalog={catalog} />
      <div className="max-w-sm">
        <StrategySelect
          label={t("scope.label")}
          value={scope}
          onChange={setScope}
          emptyLabel={t("scope.global")}
          options={(workspaces ?? []).map((w) => ({ value: w.name, label: w.name }))}
        />
      </div>
      {/* La clé remet à zéro les saisies en cours quand la portée change. */}
      <div key={scope} className="space-y-8">
        <StrategiesPanel workspace={workspace} extractors={catalog.extractors} />
        <BindingsPanel workspace={workspace} extractors={catalog.extractors} />
        <TrialPanel workspace={workspace} catalog={catalog} />
        <FailuresPanel workspace={workspace} />
      </div>
    </div>
  );
}
