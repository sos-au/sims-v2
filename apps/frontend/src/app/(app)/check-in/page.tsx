import { QrCheckIn } from "@/components/attendance/qr-check-in";

export default async function CheckInPage({
  searchParams,
}: {
  searchParams: Promise<{
    token?: string | string[];
    from?: string | string[];
  }>;
}) {
  const params = await searchParams;
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  const from = Array.isArray(params.from) ? params.from[0] : params.from;
  const kioskMode = from === "kiosk";
  return (
    <div className="page qr-check-in-route fade-in">
      <QrCheckIn initialToken={token} kioskMode={kioskMode} />
    </div>
  );
}
