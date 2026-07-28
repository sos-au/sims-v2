import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";

const DEV_NO_AUTH = process.env.NEXT_PUBLIC_DEV_NO_AUTH === "true";

// A real Clerk publishable key looks like `pk_test_…` / `pk_live_…`. The repo
// ships a placeholder, and clerkMiddleware throws a cryptic bare 500 on every
// route when handed one. Safeguard: in development, fall back to a pass-through
// when no real key is configured — so a dropped NEXT_PUBLIC_DEV_NO_AUTH flag or a
// placeholder key can't take the whole app down with an opaque error. Production
// always enforces auth (never silently disabled).
const IS_DEV = process.env.NODE_ENV !== "production";
const PUBLISHABLE_KEY = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY ?? "";
const HAS_REAL_CLERK_KEY =
  /^pk_(test|live)_/.test(PUBLISHABLE_KEY) &&
  !PUBLISHABLE_KEY.includes("placeholder");

const BYPASS_AUTH = DEV_NO_AUTH || (IS_DEV && !HAS_REAL_CLERK_KEY);

if (BYPASS_AUTH && !DEV_NO_AUTH) {
  console.warn(
    "[proxy] No real Clerk key (NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY) — running an " +
      "auth-disabled pass-through in development. Set a real pk_test_/pk_live_ key to enable auth.",
  );
}

const isPublicRoute = createRouteMatcher(["/sign-in(.*)", "/sign-up(.*)"]);

// Pass-through when auth is bypassed (explicit dev-no-auth, or dev with no real
// Clerk key); otherwise enforce Clerk auth on every non-public route.
export default BYPASS_AUTH
  ? () => NextResponse.next()
  : clerkMiddleware(async (auth, req) => {
      if (!isPublicRoute(req)) await auth.protect();
    });

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    // Always run for API routes
    "/(api|trpc)(.*)",
  ],
};
