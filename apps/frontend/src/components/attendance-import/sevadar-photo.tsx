import * as React from "react";
import Image from "next/image";
import { fileUrl } from "@/lib/api";

const SIZES = { choice: 72, listed: 56 } as const;

export type PhotoState = {
  src: string | null;
  hasPhoto: boolean;
  onError: () => void;
};

/** One call per sevadar, so the frame and NoPhotoNote agree; a new URL starts afresh. */
export function usePhoto(photoUrl: string | null): PhotoState {
  const src = fileUrl(photoUrl) ?? null;
  const [failedSrc, setFailedSrc] = React.useState<string | null>(null);
  const onError = React.useCallback(() => setFailedSrc(src), [src]);
  return { src, hasPhoto: !!src && failedSrc !== src, onError };
}

/**
 * Built from spans because it sits inside labels and buttons, which take
 * phrasing content only; the shared Avatar renders a div. The frame is hidden
 * from assistive tech so the name is read first; NoPhotoNote says "no photo"
 * after the text instead.
 */
export function SevadarPhoto({
  photo,
  size,
}: {
  photo: PhotoState;
  size: keyof typeof SIZES;
}) {
  if (!photo.src || !photo.hasPhoto) {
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
        src={photo.src}
        alt=""
        width={SIZES[size]}
        height={SIZES[size]}
        unoptimized
        onError={photo.onError}
      />
    </span>
  );
}

/** Goes after the sevadar's text, so the name is read before the note. */
export function NoPhotoNote({ photo }: { photo: PhotoState }) {
  if (photo.hasPhoto) return null;
  return <span className="sr-only"> (no photo)</span>;
}
