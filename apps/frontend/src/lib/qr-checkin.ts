const DEFAULT_APP_ORIGIN = "http://localhost:3000";
const DEFAULT_LEGACY_QR_HOST = "sims.sots.local";
const TOKEN_PATTERN = /^[A-Za-z0-9_=-]{1,128}$/;
const LEGACY_QR_PATH = /^\/qr_code\/([A-Za-z0-9=]{28})\/?$/;

function configuredAppOrigin(): URL {
  const configured =
    process.env.NEXT_PUBLIC_APP_ORIGIN?.trim() || DEFAULT_APP_ORIGIN;
  try {
    const origin = new URL(configured);
    if (
      !["http:", "https:"].includes(origin.protocol) ||
      origin.username ||
      origin.password ||
      origin.pathname !== "/" ||
      origin.search ||
      origin.hash
    ) {
      return new URL(DEFAULT_APP_ORIGIN);
    }
    return origin;
  } catch {
    return new URL(DEFAULT_APP_ORIGIN);
  }
}

function configuredLegacyQrHost(): string {
  return (
    process.env.NEXT_PUBLIC_LEGACY_QR_HOST?.trim().toLowerCase() ||
    process.env.NEXT_PUBLIC_LEGACY_HOST?.trim().toLowerCase() ||
    DEFAULT_LEGACY_QR_HOST
  );
}

function validToken(value: string): string {
  return TOKEN_PATTERN.test(value) ? value : "";
}

export function buildCheckInUrl(token: string, origin: string): string {
  return `${origin.replace(/\/+$/, "")}/check-in?token=${encodeURIComponent(token)}`;
}

export function extractQrToken(rawValue: string): string {
  const value = rawValue.trim();
  if (!value || value.includes("#")) return "";

  let url: URL;
  try {
    url = new URL(value);
  } catch {
    // Raw opaque tokens are not URLs, but still require the credential alphabet.
    return validToken(value);
  }

  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.hash
  ) {
    return "";
  }

  const appOrigin = configuredAppOrigin();
  const isCanonicalHost =
    url.host.toLowerCase() === appOrigin.host.toLowerCase();
  const isLegacyHost =
    url.hostname.toLowerCase() === configuredLegacyQrHost() && !url.port;

  if (isLegacyHost) {
    const match = LEGACY_QR_PATH.exec(url.pathname);
    return match && !url.search ? match[1] : "";
  }

  if (!isCanonicalHost || url.pathname !== "/check-in") return "";
  for (const key of ["token", "qr", "qr_code"]) {
    const token = url.searchParams.get(key);
    if (token) return validToken(token.trim());
  }
  return "";
}
