import { notFound } from "next/navigation";
import { tourHosts, type TourHost } from "@/lib/tour-allocation";
import { TourEventWorkspace } from "../../flow";

export default async function EventAllocationPage({
  params,
}: {
  params: Promise<{ host: string; eventId: string }>;
}) {
  const { host, eventId } = await params;
  if (!Object.hasOwn(tourHosts, host) || !/^[a-zA-Z0-9_-]{1,36}$/.test(eventId))
    notFound();
  return <TourEventWorkspace host={host as TourHost} eventId={eventId} />;
}
