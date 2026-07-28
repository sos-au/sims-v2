import axios from "axios";

const api = axios.create({
  baseURL: process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000",
  headers: {
    "Content-Type": "application/json",
  },
});

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/** Absolute URL for a relative file path (e.g. photo_url "/api/v1/files/{id}")
 *  so it can be used directly as an <img src>. Passes through absolute URLs and
 *  returns undefined for null/empty (so Avatar falls back to initials). */
export function fileUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  return /^https?:\/\//.test(path) ? path : `${API_BASE}${path}`;
}

const DEV_NO_AUTH = process.env.NEXT_PUBLIC_DEV_NO_AUTH === "true";

// Inject auth on every request.
api.interceptors.request.use(async (config) => {
  // Local dev-no-auth mode: the backend resolves a dev user from this header.
  if (DEV_NO_AUTH) {
    config.headers["X-Dev-User"] = "1";
    return config;
  }
  // Otherwise attach the Clerk token (exposed by a client component via useAuth).
  const tokenGetter = (
    window as typeof window & { __clerkGetToken?: () => Promise<string | null> }
  ).__clerkGetToken;
  if (tokenGetter) {
    const token = await tokenGetter();
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  }
  return config;
});

export default api;
