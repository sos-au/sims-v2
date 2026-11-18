import * as React from "react";
import Image from "next/image";
import { fileUrl } from "@/lib/api";

const SIZES = { choice: 72, listed: 56 } as const;

// The photo and the hidden note sit apart in the markup, so both read the same
// record of photos that failed to load.
const failedSources = new Set<string>();
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function useHasPhoto(photoUrl: string | null) {
  const src = fileUrl(photoUrl);
  const failed = React.useSyncExternalStore(
    subscribe,
    () => !!src && failedSources.has(src),
    () => false,
  );
  return { src, hasPhoto: !!src && !failed };
}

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
  const { src, hasPhoto } = useHasPhoto(photoUrl);
  if (!src || !hasPhoto) {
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
        onError={() => {
          failedSources.add(src);
          listeners.forEach((listener) => listener());
        }}
      />
    </span>
  );
}

/** Goes after the sevadar's text, so the name is read before the note. */
export function NoPhotoNote({ photoUrl }: { photoUrl: string | null }) {
  const { hasPhoto } = useHasPhoto(photoUrl);
  if (hasPhoto) return null;
  return <span className="sr-only"> (no photo)</span>;
}
