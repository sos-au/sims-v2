import { Avatar } from "@/components/primitives";

type Applicant = {
  display_name: string;
  sevadar_id: string | null;
  photo_url?: string | null;
  eligible?: boolean;
};

const thumbnailPath = /^\/api\/v1\/files\/[\w-]+\?variant=thumbnail$/;

export function ApplicantAvatar({
  person,
  rosterMatch,
}: {
  person: Applicant;
  rosterMatch?: Applicant;
}) {
  // Older workspaces only return thumbnails on the roster. An explicit null
  // from a newer API is authoritative, even if a roster thumbnail exists.
  const photo =
    person.photo_url === undefined &&
    person.sevadar_id === rosterMatch?.sevadar_id
      ? rosterMatch?.photo_url
      : person.photo_url;
  const src =
    person.eligible !== false &&
    person.sevadar_id &&
    photo &&
    thumbnailPath.test(photo)
      ? photo
      : undefined;
  return <Avatar size={32} name={person.display_name} src={src} />;
}
