import { redirect } from "next/navigation";

/** Saved queries now live on the Reports hub (Custom Reports redesign 1a). */
export default function SavedQueriesRedirect() {
  redirect("/reports?tab=queries");
}
