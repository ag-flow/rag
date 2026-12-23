import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen } from "@testing-library/react";
import { renderWithProviders } from "./testUtils";
import { JobDetailPanel } from "@/pages/workspace/JobDetailPanel";
import type { Job } from "@/lib/workspaces.types";

const { mockFiles } = vi.hoisted(() => ({
  mockFiles: {
    value: {
      data: undefined as
        | { files: { path: string; change_type: string }[]; total: number; limit: number }
        | undefined,
      isLoading: false,
      isError: false,
    },
  },
}));

vi.mock("@/hooks/useWorkspaces", () => ({
  useWorkspaceJobFiles: () => mockFiles.value,
}));

const baseJob: Job = {
  id: "j1",
  triggered_by: "schedule",
  source: "git",
  path: null,
  params: null,
  status: "done",
  files_changed: 3,
  files_skipped: 10,
  error_message: null,
  started_at: "2026-05-28T16:33:01Z",
  finished_at: "2026-05-28T16:33:11Z",
  duration_ms: 10100,
};

describe("JobDetailPanel", () => {
  beforeEach(() => {
    mockFiles.value = { data: undefined, isLoading: false, isError: false };
  });

  it("liste les fichiers modifiés", () => {
    mockFiles.value = {
      data: {
        files: [
          { path: "guides/new.md", change_type: "added" },
          { path: "docs/intro.md", change_type: "modified" },
        ],
        total: 2,
        limit: 1000,
      },
      isLoading: false,
      isError: false,
    };
    renderWithProviders(<JobDetailPanel name="wrk1" job={baseJob} />);
    expect(screen.getByText("guides/new.md")).toBeInTheDocument();
    expect(screen.getByText("docs/intro.md")).toBeInTheDocument();
  });

  it("affiche 'aucun détail' quand la liste est vide", () => {
    mockFiles.value = {
      data: { files: [], total: 0, limit: 1000 },
      isLoading: false,
      isError: false,
    };
    renderWithProviders(<JobDetailPanel name="wrk1" job={baseJob} />);
    expect(screen.getByText(/aucun détail de fichier/i)).toBeInTheDocument();
  });

  it("affiche le message d'erreur du job en erreur", () => {
    mockFiles.value = {
      data: { files: [], total: 0, limit: 1000 },
      isLoading: false,
      isError: false,
    };
    const errored: Job = { ...baseJob, status: "error", error_message: "boom" };
    renderWithProviders(<JobDetailPanel name="wrk1" job={errored} />);
    expect(screen.getByText("boom")).toBeInTheDocument();
  });

  it("affiche le compteur de fichiers supplémentaires si total > limit", () => {
    mockFiles.value = {
      data: { files: [{ path: "a.md", change_type: "added" }], total: 1500, limit: 1000 },
      isLoading: false,
      isError: false,
    };
    renderWithProviders(<JobDetailPanel name="wrk1" job={baseJob} />);
    // "+ 500 fichiers supplémentaires" est affiché (total - limit = 500)
    const matches = screen.getAllByText(/500/);
    expect(matches.length).toBeGreaterThan(0);
    expect(matches.some((el) => /500 fichiers/i.test(el.textContent ?? ""))).toBe(true);
  });
});

it("affiche les paramètres de la demande quand le job en porte", () => {
  mockFiles.value = { data: undefined, isLoading: false, isError: false };
  renderWithProviders(
    <JobDetailPanel
      name="ws"
      job={{
        ...baseJob,
        params: { force: true, source_url: "https://docs.example/a", content_bytes: 42 },
      }}
    />,
  );
  expect(screen.getByText("Paramètres de la demande")).toBeInTheDocument();
  expect(screen.getByText("source_url")).toBeInTheDocument();
  expect(screen.getByText("https://docs.example/a")).toBeInTheDocument();
});

it("présente le bilan d'extraction à part des autres paramètres", () => {
  const params = {
    force: true,
    extraction: {
      status: "no_text",
      extractor: "image",
      metadata: { width: 40, orientation: null },
    },
  };
  renderWithProviders(<JobDetailPanel name="wrk1" job={{ ...baseJob, params }} />);
  expect(screen.getByText("Aucun texte à indexer")).toBeInTheDocument();
  expect(screen.getByText("largeur : 40")).toBeInTheDocument();
  expect(screen.queryByText(/object Object/)).not.toBeInTheDocument();
});
