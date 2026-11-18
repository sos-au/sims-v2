import * as React from "react";
import Image from "next/image";
import { fileUrl } from "@/lib/api";

const SIZES = { choice: 72, listed: 56 } as const;

/**
 * Built from spans because it sits inside labels and buttons, which take
 * phrasing content only; the shared Avatar renders a div. The frame is hidden
 * from assistive tech so the name is read first; NoPhotoNote says "no photo"
 * after the text instead.
 */
export function SevadarPhoto({
  photoUrl,
  size,
}: {
  photoUrl: string | null;
  size: keyof typeof SIZES;
}) {
  const src = fileUrl(photoUrl);
  const [failedSrc, setFailedSrc] = React.useState<string | null>(null);
  if (!src || failedSrc === src) {
    return (
      <span
        className={`import-photo import-photo--${size} import-photo--empty`}
        aria-hidden="true"
      >
        No photo
      </span>
    );
  }
  return (
    <span className={`import-photo import-photo--${size}`} aria-hidden="true">
      <Image
        src={src}
        alt=""
        width={SIZES[size]}
        height={SIZES[size]}
        unoptimized
        onError={() => setFailedSrc(src)}
      />
    </span>
  );
}

/** Goes after the sevadar's text; a photo that fails to load stays silent. */
export function NoPhotoNote({ photoUrl }: { photoUrl: string | null }) {
  if (fileUrl(photoUrl)) return null;
  return <span className="sr-only"> (no photo)</span>;
}
