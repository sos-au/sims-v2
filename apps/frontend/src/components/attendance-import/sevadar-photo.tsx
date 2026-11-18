import * as React from "react";
import Image from "next/image";
import { fileUrl } from "@/lib/api";

const SIZES = { choice: 72, listed: 56 } as const;

/**
 * A recognition aid beside a sevadar's name; the name text carries the meaning,
 * so it is hidden from assistive tech. It is built from spans because it sits
 * inside labels and buttons, which take phrasing content only; the shared
 * Avatar renders a div.
 */
export function SevadarPhoto({
  name,
  photoUrl,
  size,
}: {
  name: string;
  photoUrl: string | null;
  size: keyof typeof SIZES;
}) {
  const src = fileUrl(photoUrl);
  const [failedSrc, setFailedSrc] = React.useState<string | null>(null);
  const showPhoto = !!src && failedSrc !== src;
  const initials = (name || "?")
    .split(" ")
    .map((word) => word[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  return (
    <span className={`import-photo import-photo--${size}`} aria-hidden="true">
      {showPhoto ? (
        <Image
          src={src}
          alt=""
          width={SIZES[size]}
          height={SIZES[size]}
          unoptimized
          onError={() => setFailedSrc(src)}
        />
      ) : (
        initials
      )}
    </span>
  );
}
