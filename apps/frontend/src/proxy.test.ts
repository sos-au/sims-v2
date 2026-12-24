import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";
import proxy from "@/proxy";

function request(path: string, cookie?: string): NextRequest {
  return new NextRequest(`http://localhost:3000${path}`, {
    headers: cookie ? { cookie } : undefined,
  });
}

describe("proxy", () => {
  it("passes API calls through without a session so login can reach the backend", () => {
    for (const path of ["/api/v1/auth/csrf", "/api/v1/auth/login", "/api"]) {
      const response = proxy(request(path));
      expect(response.headers.get("location")).toBeNull();
      expect(response.headers.get("x-middleware-next")).toBe("1");
    }
  });

  it("still sends pages without a session to sign-in", () => {
    const response = proxy(request("/sevadars"));
    expect(response.headers.get("location")).toBe(
      "http://localhost:3000/sign-in?redirect_url=%2Fsevadars",
    );
  });

  it("opens the kiosk pages without a session so a kiosk never shows sign-in", () => {
    for (const path of ["/kiosk", "/kiosk/check-in?token=abc"]) {
      const response = proxy(request(path));
      expect(response.headers.get("location")).toBeNull();
      expect(response.headers.get("x-middleware-next")).toBe("1");
    }
  });

  it("opens the today's count page without a session", () => {
    const response = proxy(request("/todays_count"));
    expect(response.headers.get("location")).toBeNull();
    expect(response.headers.get("x-middleware-next")).toBe("1");
  });

  it("does not treat a path that only starts with todays_count as open", () => {
    const response = proxy(request("/todays_counts"));
    expect(response.headers.get("location")).toContain("/sign-in");
  });

  it("does not treat a page path that only starts with kiosk as a kiosk page", () => {
    const response = proxy(request("/kiosks"));
    expect(response.headers.get("location")).toContain("/sign-in");
  });

  it("does not treat a page path that only starts with api as an API call", () => {
    const response = proxy(request("/apiary"));
    expect(response.headers.get("location")).toContain("/sign-in");
  });
});
