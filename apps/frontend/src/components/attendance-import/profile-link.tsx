import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { VIEW_PROFILE, profileLinkName } from "./import-copy";

/** Opens the sevadar's profile in a new tab, so the choice on screen stays as it is. */
export function ProfileLink({ id, name }: { id: string; name: string }) {
  return (
    <Link
      className="import-link-button"
      href={`/sevadars/${encodeURIComponent(id)}`}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={profileLinkName(name)}
    >
      {VIEW_PROFILE}
      <ExternalLink aria-hidden="true" />
    </Link>
  );
}
