import * as React from "react";
import Image from "next/image";
import { fileUrl } from "@/lib/api";

const SIZES = { choice: 72, listed: 56 } as const;

/**
 * A recognition aid beside a sevadar's name. A photo is hidden from assistive
 * tech, because the name text carries the meaning. The empty frame keeps its
 * "No photo" text readable, so a screen reader hears that there is no photo.
 * It is built from spans because it sits inside labels and buttons, which take
 * phrasing content only; the shared Avatar renders a div.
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
