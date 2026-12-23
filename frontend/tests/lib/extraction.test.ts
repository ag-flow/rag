import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import { extractionApi, fileExtension, readApiError, readExtractionReport } from "@/lib/extraction";

function stubFetch() {
  const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202, json: async () => ({}) });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("extraction", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("envoie le fichier en multipart, sans Content-Type ni champ vide", async () => {
    const fetchMock = stubFetch();
    const options = { path: "a/b.docx", title: "", force: false };
    await extractionApi.upload("eq uipe", new File(["x"], "b.docx"), options);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/admin/workspaces/eq%20uipe/files");
    expect(new Headers(init.headers).has("Content-Type")).toBe(false);
    const form = init.body as FormData;
    expect([...form.keys()]).toEqual(["path", "force", "file"]);
    expect((form.get("file") as File).name).toBe("b.docx");
  });

  it("n'ajoute le workspace à l'URL que hors de la portée globale", async () => {
    const fetchMock = stubFetch();
    await extractionApi.strategies(null);
    await extractionApi.unbind("ws", ".pdf");
    expect(fetchMock.mock.calls.map(([url]) => url as string)).toEqual([
      "/api/admin/extraction/strategies",
      "/api/admin/extraction/extensions/.pdf?workspace=ws",
    ]);
  });

  it.each([
    ["Rapport.DOCX", ".docx"],
    ["a.tar.gz", ".gz"],
    ["sans", ""],
    [".env", ""],
  ])("lit l'extension de %s", (name, expected) => {
    expect(fileExtension(name)).toBe(expected);
  });

  it("ne reconnaît que les erreurs du domaine", () => {
    const typed = new ApiError(415, { detail: { error: "file_empty", message: "vide" } });
    expect(readApiError(typed)).toEqual({ code: "file_empty", message: "vide" });
    expect(readApiError(new ApiError(422, { detail: [{ msg: "x" }] }))).toBeNull();
    expect(readApiError(new Error("réseau"))).toBeNull();
  });

  it("rend null pour un job sans bilan d'extraction", () => {
    expect(readExtractionReport(null)).toBeNull();
    expect(readExtractionReport({ extraction: "x" })).toBeNull();
  });
});
