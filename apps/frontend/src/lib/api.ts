import axios, { AxiosHeaders, type InternalAxiosRequestConfig } from "axios";
import { queryClient } from "@/lib/query-client";

// Empty means the page's own origin: the packaged web server and any reverse
// proxy in front of it forward /api to the backend, so one build works on a
// single PC and behind a server's HTTPS hostname.
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";
// Only used to parse a request path when API_BASE is relative; never contacted.
const PATH_PARSE_ORIGIN = "http://sims.invalid";
const CSRF_STORAGE_KEY = "sims.csrfToken";
const CSRF_EXEMPT_PATHS = new Set(["/api/v1/auth/login"]);
const SAFE_METHODS = new Set(["get", "head", "options"]);

let csrfToken: string | null = null;

const api = axios.create({
  baseURL: API_BASE,
  timeout: 15000,
  headers: {
    "Content-Type": "application/json",
  },
  withCredentials: true,
});

/** Absolute URL for a relative file path (e.g. photo_url "/api/v1/files/{id}")
 *  so it can be used directly as an <img src>. Passes through absolute URLs and
 *  returns undefined for null/empty (so Avatar falls back to initials). */
export function fileUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  return /^https?:\/\//.test(path) ? path : `${API_BASE}${path}`;
}

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
  if (typeof window === "undefined") return;
  try {
    if (token) window.sessionStorage.setItem(CSRF_STORAGE_KEY, token);
    else window.sessionStorage.removeItem(CSRF_STORAGE_KEY);
  } catch {
    // Session storage can be unavailable in hardened browser profiles.
  }
}

export function applyAuthenticatedSession(token: string): void {
  queryClient.clear();
  setCsrfToken(token);
}

function storedCsrfToken(): string | null {
  if (csrfToken || typeof window === "undefined") return csrfToken;
  try {
    csrfToken = window.sessionStorage.getItem(CSRF_STORAGE_KEY);
  } catch {
    csrfToken = null;
  }
  return csrfToken;
}

async function ensureCsrfToken(timeout?: number): Promise<string> {
  const current = storedCsrfToken();
  if (current) return current;
  const { data } = await axios.get<{ csrf_token: string }>(
    `${API_BASE}/api/v1/auth/csrf`,
    { withCredentials: true, timeout },
  );
  setCsrfToken(data.csrf_token);
  return data.csrf_token;
}

function requestPath(config: InternalAxiosRequestConfig): string {
  return new URL(
    config.url ?? "",
    config.baseURL || API_BASE || PATH_PARSE_ORIGIN,
  ).pathname;
}

function setRequestHeader(
  config: InternalAxiosRequestConfig,
  name: string,
  value: string,
): void {
  const headers = AxiosHeaders.from(config.headers);
  headers.set(name, value);
  config.headers = headers;
}

api.interceptors.request.use(async (config) => {
  const method = (config.method ?? "get").toLowerCase();
  if (
    !SAFE_METHODS.has(method) &&
    !CSRF_EXEMPT_PATHS.has(requestPath(config))
  ) {
    setRequestHeader(
      config,
      "x-csrf-token",
      await ensureCsrfToken(config.timeout),
    );
  }
  return config;
});

export function isKioskPath(pathname: string): boolean {
  return pathname === "/kiosk" || pathname.startsWith("/kiosk/");
}

/** Pages that report a lost session themselves instead of opening sign-in. */
export function isNoSignInPath(pathname: string): boolean {
  return isKioskPath(pathname) || pathname === "/todays_count";
}

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401 && typeof window !== "undefined") {
      setCsrfToken(null);
      const { pathname } = window.location;
      // Clearing cancels queries in flight without a result, which would
      // leave the count page loading until a reload. Its figures are open.
      if (pathname !== "/todays_count") queryClient.clear();
      // A wall kiosk has no keyboard, and most people open the count page
      // without signing in: both handle the signed-out state themselves.
      if (!pathname.startsWith("/sign-in") && !isNoSignInPath(pathname)) {
        const next = `${window.location.pathname}${window.location.search}`;
        const url = new URL("/sign-in", window.location.origin);
        if (next !== "/") url.searchParams.set("redirect_url", next);
        window.location.assign(url.toString());
      }
    }
    return Promise.reject(error);
  },
);

export async function logout(): Promise<void> {
  try {
    await api.post("/api/v1/auth/logout");
  } catch {
    // Invalid/expired sessions still need local client state cleared.
  } finally {
    setCsrfToken(null);
    queryClient.clear();
  }
}

export default api;
