import type { Metadata } from "next";
import { cookies } from "next/headers";
import { TodaysCountView } from "@/components/todays-count/todays-count-view";
import { SESSION_COOKIE_NAME } from "@/lib/session-cookie";

export const metadata: Metadata = {
  title: "Today's count — SIMS",
};

// Without a session cookie the page must not ask /users/me: the 401 would
// clear the shared cache, and most people open this page without signing in.
export default async function TodaysCountPage() {
  const hasSession = (await cookies()).has(SESSION_COOKIE_NAME);
  return <TodaysCountView hasSession={hasSession} />;
}
