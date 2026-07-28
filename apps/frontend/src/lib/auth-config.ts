/**
 * Local development auth bypass.
 *
 * When NEXT_PUBLIC_DEV_NO_AUTH=true the app runs WITHOUT Clerk:
 *  - ClerkProvider is not mounted (no publishable key needed)
 *  - the route middleware becomes a pass-through (no sign-in redirect)
 *  - the API client sends `X-Dev-User: 1` so the backend resolves a dev user
 *
 * Set it to anything else (or unset) to use real Clerk auth.
 */
export const DEV_NO_AUTH = process.env.NEXT_PUBLIC_DEV_NO_AUTH === "true";
