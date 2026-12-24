import { AxiosError } from "axios";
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

describe("401 handling", () => {
  async function postUnauthorised(pathname: string) {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");
    const assign = vi.fn();
    vi.stubGlobal("window", {
      location: {
        pathname,
        search: "?token=abc",
        origin: "http://localhost:3000",
        assign,
      },
    });
    const { default: api, setCsrfToken } = await loadApi();
    const { queryClient } = await import("@/lib/query-client");
    queryClient.setQueryData(["seed"], 1);
    api.defaults.adapter = async (config) => {
      throw new AxiosError(
        "Request failed with status code 401",
        "ERR_BAD_REQUEST",
        config,
        undefined,
        {
          data: { detail: "Not authenticated" },
          status: 401,
          statusText: "Unauthorized",
          headers: {},
          config,
        },
      );
    };
    setCsrfToken("csrf-token");
    await expect(
      api.post("/api/v1/qr-credentials/preview", {}),
    ).rejects.toMatchObject({ response: { status: 401 } });
    return { assign, cached: queryClient.getQueryData(["seed"]) };
  }

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("does not open the sign-in page on a kiosk page", async () => {
    const { assign } = await postUnauthorised("/kiosk/check-in");

    expect(assign).not.toHaveBeenCalled();
  });

  it("still opens the sign-in page elsewhere", async () => {
    const { assign } = await postUnauthorised("/check-in");

    expect(assign).toHaveBeenCalledTimes(1);
    expect(new URL(assign.mock.calls[0][0]).pathname).toBe("/sign-in");
  });

  it("does not open the sign-in page on the today's count page", async () => {
    const { assign } = await postUnauthorised("/todays_count");

    expect(assign).not.toHaveBeenCalled();
  });

  it("clears the cached queries on a 401", async () => {
    const { cached } = await postUnauthorised("/kiosk/check-in");

    expect(cached).toBeUndefined();
  });

  it("keeps the cached queries on the today's count page", async () => {
    const { cached } = await postUnauthorised("/todays_count");

    expect(cached).toBe(1);
  });

  it("treats only kiosk and today's count paths as no-sign-in pages", async () => {
    const { isNoSignInPath } = await loadApi();

    expect(isNoSignInPath("/todays_count")).toBe(true);
    expect(isNoSignInPath("/kiosk/check-in")).toBe(true);
    expect(isNoSignInPath("/todays_counts")).toBe(false);
    expect(isNoSignInPath("/todays_count/other")).toBe(false);
    expect(isNoSignInPath("/sevadars")).toBe(false);
  });

  it("treats only /kiosk paths as kiosk pages", async () => {
    const { isKioskPath } = await loadApi();

    expect(isKioskPath("/kiosk")).toBe(true);
    expect(isKioskPath("/kiosk/check-in")).toBe(true);
    expect(isKioskPath("/kiosks")).toBe(false);
    expect(isKioskPath("/check-in")).toBe(false);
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
