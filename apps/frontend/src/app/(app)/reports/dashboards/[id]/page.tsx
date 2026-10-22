"use client";

import { useParams, useSearchParams } from "next/navigation";
import { DashboardView } from "@/components/reports/dashboard-view";

export default function DashboardDetailPage() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  return (
    <DashboardView
      dashboardId={params.id}
      startInEditMode={searchParams.get("edit") === "1"}
    />
  );
}
