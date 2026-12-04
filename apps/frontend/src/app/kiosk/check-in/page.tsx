import { KioskCheckIn } from "@/components/attendance/kiosk-check-in";

// Outside the (app) group on purpose: a wall kiosk shows no sidebar, top bar
// or sign-in page, only the check-in screen and its result.
export default async function KioskCheckInPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string | string[] }>;
}) {
  const params = await searchParams;
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return <KioskCheckIn initialToken={token} />;
}
