import type { ExtractionStrategy, ExtractorOut } from "@/lib/extraction.types";

export interface StrategyOption {
  value: string;
  label: string;
}

export function compatibleStrategies(
  strategies: ExtractionStrategy[],
  extractors: ExtractorOut[],
  extension: string,
): ExtractionStrategy[] {
  const slugs = new Set(
    extractors.filter((e) => e.extensions.includes(extension)).map((e) => e.slug),
  );
  return strategies.filter((s) => slugs.has(s.extractor_slug));
}

/** Stratégies qu'un dépôt peut demander, par slug. Celle du workspace masque la
 * globale de même slug, y compris désactivée : le serveur ne se replie pas. */
export function selectableStrategies(
  strategies: ExtractionStrategy[],
  extractors: ExtractorOut[],
  extension: string,
): StrategyOption[] {
  const bySlug = new Map<string, ExtractionStrategy>();
  for (const strategy of strategies) {
    if (strategy.scope === "workspace" || !bySlug.has(strategy.slug)) {
      bySlug.set(strategy.slug, strategy);
    }
  }
  return compatibleStrategies([...bySlug.values()], extractors, extension)
    .filter((s) => s.enabled && s.extractor_status === "available")
    .map((s) => ({ value: s.slug, label: s.label }));
}
