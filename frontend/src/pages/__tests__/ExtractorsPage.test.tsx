import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  CATALOG,
  domainError,
  makeBinding,
  makeStrategy,
} from "@/pages/extraction/__tests__/fixtures";
import { renderWithProviders } from "@/pages/workspace/__tests__/testUtils";
import { ExtractorsPage } from "@/pages/ExtractorsPage";

const { api, toast } = vi.hoisted(() => ({
  toast: vi.fn(),
  api: {
    catalog: vi.fn(),
    setEnabled: vi.fn(),
    strategies: vi.fn(),
    createStrategy: vi.fn(),
    patchStrategy: vi.fn(),
    removeStrategy: vi.fn(),
    bindings: vi.fn(),
    bind: vi.fn(),
    unbind: vi.fn(),
    tryFile: vi.fn(),
    failures: vi.fn(),
  },
}));

vi.mock("@/lib/extraction", async (original) => ({
  ...(await original<typeof import("@/lib/extraction")>()),
  extractionApi: api,
}));
vi.mock("@/lib/workspaces", () => ({
  workspacesApi: { list: () => Promise.resolve([{ name: "equipe" }]) },
}));
vi.mock("@/hooks/useToast", () => ({ useToast: () => ({ toast }) }));

const panel = async (name: string) => within(await screen.findByRole("region", { name }));

async function chooseScope(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await screen.findByRole("combobox", { name: /Portée/ }));
  await user.click(await screen.findByRole("option", { name }));
}

describe("ExtractorsPage", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.catalog.mockResolvedValue(CATALOG);
    api.strategies.mockResolvedValue([makeStrategy()]);
    api.bindings.mockResolvedValue([makeBinding()]);
    api.failures.mockResolvedValue([]);
  });

  it("présente version, formats, capacités et santé de chaque extracteur", async () => {
    api.catalog.mockResolvedValue({
      ...CATALOG,
      extractors: [{ ...CATALOG.extractors[0], healthy: false }],
      unavailable_modules: [{ module: "rag.x", reason: "ImportError" }],
    });
    renderWithProviders(<ExtractorsPage />);
    const row = within(await screen.findByRole("row", { name: /Word \(\.docx\)/ }));
    expect(row.getByText("1.0.0")).toBeInTheDocument();
    expect(row.getByText("titres")).toBeInTheDocument();
    expect(row.getByText("En défaut")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("rag.x (ImportError)");
  });

  it("désactive un extracteur et explique un refus", async () => {
    api.setEnabled.mockRejectedValue(domainError(409, "extractor_not_installed"));
    renderWithProviders(<ExtractorsPage />);
    await userEvent.click(await screen.findByRole("switch", { name: "Activer docx" }));
    expect(api.setEnabled).toHaveBeenCalledWith("docx", false);
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({ title: "L'extracteur de ce format n'est pas installé." }),
      ),
    );
  });

  it("crée une stratégie avec les réglages déclarés par l'extracteur", async () => {
    const user = userEvent.setup();
    api.createStrategy.mockResolvedValue(makeStrategy());
    renderWithProviders(<ExtractorsPage />);
    await user.click(await screen.findByRole("button", { name: "Nouvelle stratégie" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText("Nom"), "Sans notes");
    await user.click(dialog.getByRole("switch", { name: "Lire les notes de bas de page" }));
    await user.click(dialog.getByRole("button", { name: "Enregistrer" }));
    expect(api.createStrategy).toHaveBeenCalledWith(null, {
      label: "Sans notes",
      extractor_slug: "docx",
      params: { include_notes: false },
      enabled: true,
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("garde le formulaire ouvert avec la raison quand la modification est refusée", async () => {
    const user = userEvent.setup();
    api.strategies.mockResolvedValue([makeStrategy({ extractor_slug: "pdf" })]);
    api.patchStrategy.mockRejectedValue(domainError(409, "extraction_strategy_slug_conflict"));
    renderWithProviders(<ExtractorsPage />);
    await user.click(await screen.findByRole("button", { name: "Modifier" }));
    const field = await screen.findByLabelText("Texte minimal d'une page");
    await user.clear(field);
    await user.type(field, "5");
    await user.click(screen.getByRole("button", { name: "Enregistrer" }));
    expect(api.patchStrategy).toHaveBeenCalledWith(null, "s-docx", {
      label: "Word standard",
      params: { min_page_chars: 5 },
      enabled: true,
    });
    expect(await screen.findByRole("alert")).toHaveTextContent("Une stratégie porte déjà ce nom");
  });

  it("interdit de supprimer une stratégie encore associée", async () => {
    const user = userEvent.setup();
    api.strategies.mockResolvedValue([makeStrategy({ used_by_extensions: 2 })]);
    renderWithProviders(<ExtractorsPage />);
    await user.click(await screen.findByRole("button", { name: "Supprimer" }));
    const alert = within(await screen.findByRole("alertdialog"));
    expect(alert.getByText(/2 extensions utilisent encore/)).toBeInTheDocument();
    expect(alert.getByRole("button", { name: "Supprimer" })).toBeDisabled();
  });

  it("montre la provenance et surcharge l'association dans un workspace", async () => {
    const user = userEvent.setup();
    const own = makeStrategy({ id: "s-own", scope: "workspace", label: "Équipe", slug: "x" });
    api.strategies.mockResolvedValue([own, makeStrategy()]);
    renderWithProviders(<ExtractorsPage />);
    await chooseScope(user, "equipe");

    const bindings = await panel("Stratégie par extension");
    const row = within(await bindings.findByRole("row", { name: /^\.docx/ }));
    expect(row.getByText("global")).toBeInTheDocument();
    expect(row.queryByRole("button", { name: /Retirer/ })).not.toBeInTheDocument();
    // La globale s'affiche mais ne se modifie pas depuis un workspace.
    expect(screen.getAllByRole("button", { name: "Modifier" })).toHaveLength(1);

    await user.click(row.getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: "Équipe (workspace)" }));
    expect(api.bind).toHaveBeenCalledWith("equipe", ".docx", "s-own");
  });

  it("revient au réglage global depuis un workspace", async () => {
    const user = userEvent.setup();
    api.bindings.mockResolvedValue([makeBinding({ binding_scope: "workspace" })]);
    renderWithProviders(<ExtractorsPage />);
    await chooseScope(user, "equipe");
    await user.click(await screen.findByRole("button", { name: /Retirer l'association/ }));
    expect(api.unbind).toHaveBeenCalledWith("equipe", ".docx");
  });

  it("essaie un fichier et affiche le texte obtenu", async () => {
    const user = userEvent.setup();
    api.tryFile.mockResolvedValue({
      strategy_slug: "extract.docx",
      strategy_origin: "global",
      duration_ms: 12,
      report: { status: "partial", notices: [{ code: "visuals_ignored", locations: [2, 4] }] },
      markdown: "# Bonjour",
      truncated: true,
    });
    renderWithProviders(<ExtractorsPage />);
    const trial = await panel("Essayer une extraction");
    const file = new File(["x"], "a.docx");
    await user.upload(trial.getByLabelText(/Choisir un fichier/), file);
    await user.click(trial.getByRole("button", { name: "Lancer l'essai" }));
    expect(await trial.findByText("# Bonjour")).toBeInTheDocument();
    expect(api.tryFile).toHaveBeenCalledWith(null, file, "");
    expect(trial.getByText(/n'ont pas été lus.*2, 4/)).toBeInTheDocument();
    expect(trial.getByText(/Aperçu limité/)).toBeInTheDocument();
  });

  it("liste les échecs récents avec une raison compréhensible", async () => {
    api.failures.mockResolvedValue([
      {
        job_id: "j",
        workspace_name: "equipe",
        path: "scan.pdf",
        finished_at: null,
        error: "ocr_required",
        message: "technique",
      },
    ]);
    renderWithProviders(<ExtractorsPage />);
    const failures = await panel("Extractions récentes en échec");
    expect(await failures.findByText("scan.pdf")).toBeInTheDocument();
    expect(failures.getByText(/il faut un OCR/)).toBeInTheDocument();
  });

  it("signale un catalogue illisible", async () => {
    api.catalog.mockRejectedValue(new Error("panne"));
    renderWithProviders(<ExtractorsPage />);
    expect(await screen.findByText("Impossible de charger les extracteurs.")).toBeInTheDocument();
  });
});
