import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  CATALOG,
  domainError,
  makeBinding,
  makeStrategy,
} from "@/pages/extraction/__tests__/fixtures";
import { WorkspaceFilesTab } from "@/pages/workspace/WorkspaceFilesTab";
import { renderWithProviders } from "./testUtils";

const { api, getJob } = vi.hoisted(() => ({
  api: { catalog: vi.fn(), strategies: vi.fn(), bindings: vi.fn(), upload: vi.fn() },
  getJob: vi.fn(),
}));

vi.mock("@/lib/extraction", async (original) => ({
  ...(await original<typeof import("@/lib/extraction")>()),
  extractionApi: api,
}));
vi.mock("@/lib/workspaces", () => ({ workspacesApi: { getJob } }));
vi.mock("@/hooks/useChunkingStrategies", () => ({
  useChunkingStrategies: () => ({ data: [{ slug: "std.prose", label: "Prose" }] }),
}));

const DROP = /Choisir un fichier/;
const FILE = new File(["contenu"], "Rapport.DOCX");

async function deposit(file = FILE) {
  const user = userEvent.setup({ applyAccept: false });
  renderWithProviders(<WorkspaceFilesTab name="equipe" />);
  await user.upload(await screen.findByLabelText(DROP), file);
  return user;
}

describe("WorkspaceFilesTab", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.catalog.mockResolvedValue(CATALOG);
    api.strategies.mockResolvedValue([makeStrategy()]);
    api.bindings.mockResolvedValue([
      makeBinding(),
      makeBinding({ extension: ".pdf", extractor_status: "disabled" }),
    ]);
    api.upload.mockResolvedValue({ job_id: "j1" });
  });

  it("n'annonce que les formats utilisables, avec la taille maximale", async () => {
    renderWithProviders(<WorkspaceFilesTab name="equipe" />);
    expect(await screen.findByText("Formats : .docx — 2 Mo maximum")).toBeInTheDocument();
  });

  it("prévient quand aucun format n'est actif", async () => {
    api.bindings.mockResolvedValue([]);
    renderWithProviders(<WorkspaceFilesTab name="equipe" />);
    expect(await screen.findByText(/Aucun format n'est actif/)).toBeInTheDocument();
  });

  it("envoie le fichier avec les stratégies choisies puis suit son job", async () => {
    getJob.mockResolvedValueOnce({ status: "running", params: null }).mockResolvedValue({
      status: "done",
      params: { extraction: { status: "complete", extractor: "docx" } },
    });
    const user = await deposit();
    await user.type(screen.getByLabelText(/Chemin/), "rh/r.docx");
    await user.click(screen.getByRole("combobox", { name: "Stratégie d'extraction" }));
    await user.click(await screen.findByRole("option", { name: "Word standard" }));
    await user.click(screen.getByRole("combobox", { name: "Stratégie de chunking" }));
    await user.click(await screen.findByRole("option", { name: "Prose" }));
    await user.click(screen.getByRole("button", { name: "Déposer" }));

    expect(api.upload).toHaveBeenCalledWith("equipe", FILE, {
      path: "rh/r.docx",
      extractor_strategy: "extract.docx",
      chunking_strategy: "std.prose",
      force: false,
    });
    expect(await screen.findByText("Extraction et indexation…")).toBeInTheDocument();
    expect(await screen.findByText("Traité", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(getJob).toHaveBeenCalledWith("equipe", "j1");
  });

  it.each([
    ["vide", new File([], "a.docx"), /fichier est vide/],
    ["trop gros", new File([new Uint8Array(2 * 1024 * 1024 + 1)], "a.docx"), /taille autorisée/],
    ["d'un format non géré", new File(["x"], "a.zip"), /Aucune stratégie d'extraction/],
  ])("bloque un fichier %s avant l'envoi", async (_cas, file, message) => {
    await deposit(file);
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(screen.getByRole("button", { name: "Déposer" })).toBeDisabled();
  });

  it("traduit le refus du serveur", async () => {
    api.upload.mockRejectedValue(domainError(415, "file_type_mismatch"));
    const user = await deposit();
    await user.click(screen.getByRole("button", { name: "Déposer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/ne correspond pas à son extension/);
  });

  it("dit qu'un document numérisé demande un OCR", async () => {
    getJob.mockResolvedValue({
      status: "error",
      error_message: "technique",
      params: { extraction: { status: "error", error: "ocr_required", message: "technique" } },
    });
    const user = await deposit();
    await user.click(screen.getByRole("button", { name: "Déposer" }));
    expect(await screen.findByText(/il faut un OCR/)).toBeInTheDocument();
    expect(screen.queryByText("technique")).not.toBeInTheDocument();
  });

  it("montre l'erreur du job quand l'extraction avait réussi", async () => {
    getJob.mockResolvedValue({
      status: "error",
      error_message: "embeddings indisponibles",
      params: { extraction: { status: "complete" } },
    });
    const user = await deposit();
    await user.click(screen.getByRole("button", { name: "Déposer" }));
    expect(await screen.findByText("embeddings indisponibles")).toBeInTheDocument();
  });
});
