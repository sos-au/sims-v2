import { Avatar } from "@/components/primitives";
import { fileUrl } from "@/lib/api";

/** A recognition aid beside a sevadar's name; the name text carries the meaning, so it is hidden from assistive tech. */
export function SevadarPhoto({
  name,
  photoUrl,
  size,
}: {
  name: string;
  photoUrl: string | null;
  size: number;
}) {
  return (
    <span className="import-photo" aria-hidden="true">
      <Avatar name={name} size={size} square src={fileUrl(photoUrl)} />
    </span>
  );
}
