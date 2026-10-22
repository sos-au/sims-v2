import { redirect } from "next/navigation";

/** Dashboards now live on the Reports hub (Custom Reports redesign 1a). */
export default function DashboardsRedirect() {
  redirect("/reports?tab=dashboards");
}
