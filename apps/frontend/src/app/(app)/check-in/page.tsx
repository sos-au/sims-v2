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
    <div
      className="qr-check-in-route fade-in"
      style={{
        height: "100dvh",
        padding: "12px 16px",
        display: "flex",
        flexDirection: "column",
        minHeight: 0,
      }}
    >
      <QrCheckIn initialToken={token} kioskMode={kioskMode} />
    </div>
  );
}
