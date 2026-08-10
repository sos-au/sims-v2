export function buildCheckInUrl(token: string, origin: string): string {
  return `${origin.replace(/\/+$/, "")}/check-in?token=${encodeURIComponent(token)}`;
}

export function extractQrToken(rawValue: string): string {
  const value = rawValue.trim();
  if (!value) return "";

  try {
    const url = new URL(value);
    for (const key of ["token", "qr", "qr_code"]) {
      const token = url.searchParams.get(key)?.trim();
      if (token) return token;
    }
  } catch {
    // Raw opaque tokens are not URLs.
  }

  return value;
}
