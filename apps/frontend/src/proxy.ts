import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { SESSION_COOKIE_NAME } from "@/lib/session-cookie";

// A wall kiosk must never land on sign-in; its pages hold no data of their own
// and report a lost session themselves. Today's count is open by design
// (Decision 042): the page shows its breakdown only to a permitted session.
const PUBLIC_PATHS = ["/sign-in", "/sign-up", "/kiosk", "/todays_count"];

function isPublicRoute(pathname: string): boolean {
  return PUBLIC_PATHS.some(
    (path) => pathname === path || pathname.startsWith(`${path}/`),
  );
}

// /api is forwarded to the backend, which authenticates every route itself.
// Redirecting it here would bounce the CSRF and login calls to a sign-in page.
function isApiRoute(pathname: string): boolean {
  return pathname === "/api" || pathname.startsWith("/api/");
}

function signInUrl(request: NextRequest): URL {
  const url = new URL("/sign-in", request.url);
  const next = `${request.nextUrl.pathname}${request.nextUrl.search}`;
  if (next !== "/") url.searchParams.set("redirect_url", next);
  return url;
}

export default function proxy(request: NextRequest) {
  const pathname = request.nextUrl.pathname;
  const hasSession = request.cookies.has(SESSION_COOKIE_NAME);

  if (isPublicRoute(pathname) || isApiRoute(pathname)) {
    return NextResponse.next();
  }

  if (!hasSession) return NextResponse.redirect(signInUrl(request));
  return NextResponse.next();
}

export const config = {
  matcher: [
    // Skip Next.js internals and all static files, unless found in search params
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
  ],
};
