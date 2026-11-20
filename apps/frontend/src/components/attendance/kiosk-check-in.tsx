"use client";

import * as React from "react";
import { useRouter } from "next/navigation";
import { QrCheckIn } from "@/components/attendance/qr-check-in";

export function KioskCheckIn({ initialToken }: { initialToken?: string }) {
  const router = useRouter();
  const returnToWelcome = React.useCallback(() => {
    router.replace("/kiosk");
  }, [router]);

  return (
    <div className="kiosk-check-in field-sheet qr-check-in-route">
      <QrCheckIn initialToken={initialToken} onKioskReturn={returnToWelcome} />
    </div>
  );
}
