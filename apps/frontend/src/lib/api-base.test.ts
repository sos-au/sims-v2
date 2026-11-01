import { afterEach, describe, expect, it, vi } from "vitest";
import nextConfig from "../../next.config.mjs";

async function loadApi() {
  vi.resetModules();
  return import("@/lib/api");
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("API base", () => {
  it("calls the API at the page's own origin when no API URL is built in", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");
    const { default: api, fileUrl } = await loadApi();

    expect(api.defaults.baseURL).toBe("");
    expect(fileUrl("/api/v1/files/file-1")).toBe("/api/v1/files/file-1");
  });

  it("attaches CSRF to same-origin writes and exempts login", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");
    const { default: api, setCsrfToken } = await loadApi();
    const sent: Record<string, string | undefined> = {};
    api.defaults.adapter = async (config) => {
      sent[config.url ?? ""] = config.headers?.get?.("x-csrf-token") as
        string | undefined;
      return { data: {}, status: 200, statusText: "OK", headers: {}, config };
    };
    setCsrfToken("csrf-token");

    await api.post("/api/v1/sevadars", {});
    await api.post("/api/v1/auth/login", {});

    expect(sent["/api/v1/sevadars"]).toBe("csrf-token");
    expect(sent["/api/v1/auth/login"]).toBeUndefined();
  });

  it("keeps an explicit API URL for server deployments", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://sims-mel.sosau.org");
    const { default: api, fileUrl } = await loadApi();

    expect(api.defaults.baseURL).toBe("https://sims-mel.sosau.org");
    expect(fileUrl("/api/v1/files/file-1")).toBe(
      "https://sims-mel.sosau.org/api/v1/files/file-1",
    );
  });
});

describe("next.config rewrites", () => {
  it("forwards same-origin API calls to the local backend", async () => {
    const rewrites = await nextConfig.rewrites?.();

    expect(rewrites).toEqual([
      {
        source: "/api/:path*",
        destination: "http://127.0.0.1:8000/api/:path*",
      },
    ]);
  });
});
