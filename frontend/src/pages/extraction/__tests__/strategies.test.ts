import { describe, expect, it } from "vitest";
import { selectableStrategies } from "@/pages/extraction/strategies";
import { CATALOG, makeStrategy } from "./fixtures";

const slugs = (strategies: ReturnType<typeof makeStrategy>[], extension = ".docx") =>
  selectableStrategies(strategies, CATALOG.extractors, extension);

describe("selectableStrategies", () => {
  it("ne retient que les stratégies qui lisent l'extension", () => {
    const pdf = makeStrategy({ id: "p", slug: "extract.pdf", label: "P", extractor_slug: "pdf" });
    expect(slugs([makeStrategy(), pdf], ".pdf")).toEqual([{ value: "extract.pdf", label: "P" }]);
  });

  it("écarte une stratégie désactivée ou dont l'extracteur est indisponible", () => {
    expect(slugs([makeStrategy({ enabled: false })])).toEqual([]);
    expect(slugs([makeStrategy({ extractor_status: "disabled" })])).toEqual([]);
  });

  it("masque la globale par celle du workspace, même désactivée", () => {
    const own = makeStrategy({ id: "w", scope: "workspace", label: "Équipe" });
    expect(slugs([own, makeStrategy()])).toEqual([{ value: "extract.docx", label: "Équipe" }]);
    expect(slugs([makeStrategy(), { ...own, enabled: false }])).toEqual([]);
  });
});
