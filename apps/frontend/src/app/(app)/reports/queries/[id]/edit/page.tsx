"use client";

import { useParams } from "next/navigation";
import { QueryEditor } from "@/components/reports/query-editor";

export default function EditQueryPage() {
  const params = useParams<{ id: string }>();
  return <QueryEditor queryId={params.id} />;
}
