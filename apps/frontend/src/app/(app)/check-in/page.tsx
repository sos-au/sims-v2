import { QrCheckIn } from "@/components/attendance/qr-check-in";

export default async function CheckInPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string | string[] }>;
}) {
  const params = await searchParams;
  const token = Array.isArray(params.token) ? params.token[0] : params.token;
  return (
    <div className="page fade-in">
      <div className="page-head">
        <div>
          <div className="eyebrow">Attendance</div>
          <h1 className="title">Check-in</h1>
          <p className="faint" style={{ fontSize: 13, margin: "4px 0 0" }}>
            Scan a sevadar card or review a card link.
          </p>
        </div>
      </div>
      <QrCheckIn initialToken={token} />
    </div>
  );
}
