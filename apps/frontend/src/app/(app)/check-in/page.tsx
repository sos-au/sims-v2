import { QrCheckIn } from "@/components/attendance/qr-check-in";

export default async function CheckInPage({
  searchParams,
}: {
  searchParams: Promise<{
    token?: string | string[];
  }>;
}) {
  const params = await searchParams;
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return (
    <div className="page qr-check-in-route fade-in">
      <QrCheckIn initialToken={token} />
    </div>
  );
}
