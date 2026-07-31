"use client";

import * as React from "react";
import Image from "next/image";

const MASTER_WIDTH = 800;
const MASTER_HEIGHT = 1000;
const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
const MAX_SOURCE_PIXELS = 40_000_000;
const MAX_PREVIEW_PIXELS = 20_000_000;
const IMAGE_TYPES = /^(image\/jpe?g|image\/png|image\/webp)$/;

export type CropRect = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export type HeadshotSelection = {
  file: File;
  x: number;
  y: number;
  width: number;
  height: number;
};

export function cropRectFor(
  width: number,
  height: number,
  horizontal: number,
  vertical: number,
): CropRect {
  const cropWidth = Math.min(width, height * (MASTER_WIDTH / MASTER_HEIGHT));
  const cropHeight = cropWidth * (MASTER_HEIGHT / MASTER_WIDTH);
  const xPosition = Math.min(1, Math.max(0, horizontal));
  const yPosition = Math.min(1, Math.max(0, vertical));
  return {
    x: (width - cropWidth) * xPosition,
    y: (height - cropHeight) * yPosition,
    width: cropWidth,
    height: cropHeight,
  };
}

function readUint24(view: DataView, offset: number, littleEndian = false) {
  if (littleEndian) {
    return (
      view.getUint8(offset) |
      (view.getUint8(offset + 1) << 8) |
      (view.getUint8(offset + 2) << 16)
    );
  }
  return (
    (view.getUint8(offset) << 16) |
    (view.getUint8(offset + 1) << 8) |
    view.getUint8(offset + 2)
  );
}

function textAt(bytes: Uint8Array, offset: number, length: number) {
  return String.fromCharCode(...bytes.slice(offset, offset + length));
}

function declaredImageDimensions(bytes: Uint8Array): [number, number] | null {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (
    bytes.length >= 24 &&
    bytes[0] === 0x89 &&
    textAt(bytes, 1, 3) === "PNG"
  ) {
    return [view.getUint32(16), view.getUint32(20)];
  }
  if (
    bytes.length >= 30 &&
    textAt(bytes, 0, 4) === "RIFF" &&
    textAt(bytes, 8, 4) === "WEBP"
  ) {
    for (let offset = 12; offset + 8 <= bytes.length;) {
      const type = textAt(bytes, offset, 4);
      const size = view.getUint32(offset + 4, true);
      const data = offset + 8;
      if (type === "VP8X" && data + 10 <= bytes.length) {
        return [
          readUint24(view, data + 4, true) + 1,
          readUint24(view, data + 7, true) + 1,
        ];
      }
      if (type === "VP8L" && data + 5 <= bytes.length && bytes[data] === 0x2f) {
        const bits = view.getUint32(data + 1, true);
        return [1 + (bits & 0x3fff), 1 + ((bits >> 14) & 0x3fff)];
      }
      if (type === "VP8 " && data + 10 <= bytes.length) {
        for (let index = data; index + 9 < bytes.length; index += 1) {
          if (
            bytes[index] === 0x9d &&
            bytes[index + 1] === 0x01 &&
            bytes[index + 2] === 0x2a
          ) {
            return [
              view.getUint16(index + 3, true) & 0x3fff,
              view.getUint16(index + 5, true) & 0x3fff,
            ];
          }
        }
      }
      offset += 8 + size + (size % 2);
    }
  }
  if (bytes.length >= 4 && bytes[0] === 0xff && bytes[1] === 0xd8) {
    for (
      let offset = 2, segments = 0;
      offset + 8 < bytes.length && segments < 1024;
      segments += 1
    ) {
      if (bytes[offset] !== 0xff) {
        offset += 1;
        continue;
      }
      let markerOffset = offset + 1;
      while (markerOffset < bytes.length && bytes[markerOffset] === 0xff) {
        markerOffset += 1;
      }
      if (markerOffset >= bytes.length) return null;
      const marker = bytes[markerOffset];
      if (marker === 0xda || marker === 0xd9) break;
      if ((marker >= 0xd0 && marker <= 0xd7) || marker === 0x01) {
        offset = markerOffset + 1;
        continue;
      }
      if (markerOffset + 2 >= bytes.length) return null;
      const length = view.getUint16(markerOffset + 1);
      if (length < 2 || markerOffset + 1 + length > bytes.length) return null;
      if (
        marker >= 0xc0 &&
        marker <= 0xcf &&
        ![0xc4, 0xc8, 0xcc].includes(marker)
      ) {
        if (length < 7) return null;
        return [
          view.getUint16(markerOffset + 6),
          view.getUint16(markerOffset + 4),
        ];
      }
      offset = markerOffset + 1 + length;
    }
  }
  return null;
}

async function checkPixelLimit(
  file: File,
): Promise<"source" | "preview" | "unknown" | null> {
  const header = new Uint8Array(await file.arrayBuffer());
  const recognised =
    (header.length >= 4 && header[0] === 0xff && header[1] === 0xd8) ||
    (header.length >= 8 &&
      header[0] === 0x89 &&
      textAt(header, 1, 3) === "PNG") ||
    (header.length >= 12 &&
      textAt(header, 0, 4) === "RIFF" &&
      textAt(header, 8, 4) === "WEBP");
  if (!recognised) return null;
  const dimensions = declaredImageDimensions(header);
  if (!dimensions) return "unknown";
  const pixels = dimensions[0] * dimensions[1];
  if (pixels > MAX_SOURCE_PIXELS) return "source";
  if (pixels > MAX_PREVIEW_PIXELS) return "preview";
  return null;
}

export function HeadshotEditor({
  name,
  children,
  disabled = false,
  onUpload,
  style,
}: {
  name: string;
  children: React.ReactNode;
  disabled?: boolean;
  onUpload: (selection: HeadshotSelection) => void;
  style?: React.CSSProperties;
}) {
  const inputRef = React.useRef<HTMLInputElement>(null);
  const triggerRef = React.useRef<HTMLButtonElement>(null);
  const dialogRef = React.useRef<HTMLDivElement>(null);
  const pickToken = React.useRef(0);
  const [source, setSource] = React.useState<{
    file: File;
    url: string;
  } | null>(null);
  const [image, setImage] = React.useState<HTMLImageElement | null>(null);
  const [horizontal, setHorizontal] = React.useState(0.5);
  const [vertical, setVertical] = React.useState(0.5);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    return () => {
      pickToken.current += 1;
    };
  }, []);

  React.useEffect(() => {
    if (!source) return;
    const firstFocusable = dialogRef.current?.querySelector<HTMLElement>(
      "button:not([disabled]), input:not([disabled])",
    );
    firstFocusable?.focus();

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        pickToken.current += 1;
        setSource(null);
        setImage(null);
        setError(null);
        triggerRef.current?.focus();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
        "button:not([disabled]), input:not([disabled])",
      );
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      URL.revokeObjectURL(source.url);
    };
  }, [source]);

  function closeEditor() {
    pickToken.current += 1;
    setSource(null);
    setImage(null);
    setError(null);
    triggerRef.current?.focus();
  }

  async function onPhotoPick(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    const token = pickToken.current + 1;
    pickToken.current = token;
    if (!IMAGE_TYPES.test(file.type)) {
      setError("Please choose a JPEG, PNG, or WEBP image.");
      return;
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      setError("Image is too large (max 25 MB).");
      return;
    }
    try {
      const pixelLimit = await checkPixelLimit(file);
      if (token !== pickToken.current) return;
      if (pixelLimit === "source") {
        setError("Image dimensions are too large.");
        return;
      }
      if (pixelLimit === "preview") {
        setError("Image is too large to preview on this device.");
        return;
      }
      if (pixelLimit === "unknown") {
        setError("Could not read image dimensions. Try another file.");
        return;
      }
    } catch {
      if (token !== pickToken.current) return;
      setError("Could not read image dimensions. Try another file.");
      return;
    }
    if (token !== pickToken.current) return;
    setError(null);
    setImage(null);
    setHorizontal(0.5);
    setVertical(0.5);
    setSource({ file, url: URL.createObjectURL(file) });
  }

  function onImageLoad(event: React.SyntheticEvent<HTMLImageElement>) {
    const candidate = event.currentTarget;
    if (candidate.naturalWidth * candidate.naturalHeight > MAX_PREVIEW_PIXELS) {
      setError("Image dimensions are too large.");
      setImage(null);
      return;
    }
    setError(null);
    setImage(candidate);
  }

  function confirmCrop() {
    if (!source || !image) return;
    setError(null);
    try {
      const crop = cropRectFor(
        image.naturalWidth,
        image.naturalHeight,
        horizontal,
        vertical,
      );
      onUpload({
        file: source.file,
        x: crop.x / image.naturalWidth,
        y: crop.y / image.naturalHeight,
        width: crop.width / image.naturalWidth,
        height: crop.height / image.naturalHeight,
      });
      closeEditor();
    } catch {
      setError("Could not prepare this image. Try another file.");
    }
  }

  return (
    <>
      <button
        type="button"
        ref={triggerRef}
        onClick={() => inputRef.current?.click()}
        aria-label={`Change photo for ${name}`}
        disabled={disabled}
        style={style}
      >
        {children}
      </button>
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        capture="user"
        aria-label="Choose headshot"
        style={{ display: "none" }}
        onChange={onPhotoPick}
      />
      {error && !source && (
        <p role="alert" style={{ color: "var(--danger)", fontSize: 13 }}>
          {error}
        </p>
      )}

      {source && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="headshot-editor-title"
          style={{
            position: "fixed",
            inset: 0,
            zIndex: 100,
            display: "grid",
            placeItems: "center",
            padding: 12,
            background: "rgb(15 23 42 / 0.62)",
          }}
        >
          <div
            ref={dialogRef}
            style={{
              width: "min(100%, 420px)",
              maxHeight: "calc(100dvh - 24px)",
              overflow: "auto",
              borderRadius: 16,
              padding: 20,
              background: "var(--surface)",
              color: "var(--ink)",
              boxShadow: "0 20px 60px rgb(15 23 42 / 0.28)",
            }}
          >
            <h2 id="headshot-editor-title" style={{ margin: "0 0 6px" }}>
              Adjust headshot
            </h2>
            <p className="muted" style={{ margin: "0 0 16px", fontSize: 13 }}>
              Position face inside 4:5 frame. Server validates final image.
            </p>
            <div
              style={{
                width: "min(100%, 320px)",
                aspectRatio: "4 / 5",
                margin: "0 auto 18px",
                overflow: "hidden",
                borderRadius: 12,
                background: "var(--line)",
                position: "relative",
              }}
            >
              <Image
                src={source.url}
                alt="Headshot preview"
                width={MASTER_WIDTH}
                height={MASTER_HEIGHT}
                unoptimized
                onLoad={onImageLoad}
                onError={() => {
                  setImage(null);
                  setError("Could not read this image. Try another file.");
                }}
                style={{
                  width: "100%",
                  height: "100%",
                  objectFit: "cover",
                  objectPosition: `${horizontal * 100}% ${vertical * 100}%`,
                  imageOrientation: "from-image",
                }}
              />
            </div>
            <label style={{ display: "grid", gap: 6, fontSize: 13 }}>
              Horizontal position
              <input
                type="range"
                min="0"
                max="1"
                step="0.01"
                value={horizontal}
                aria-label="Horizontal position"
                onChange={(event) => setHorizontal(Number(event.target.value))}
              />
            </label>
            <label
              style={{ display: "grid", gap: 6, marginTop: 12, fontSize: 13 }}
            >
              Vertical position
              <input
                type="range"
                min="0"
                max="1"
                step="0.01"
                value={vertical}
                aria-label="Vertical position"
                onChange={(event) => setVertical(Number(event.target.value))}
              />
            </label>
            {error && (
              <p role="alert" style={{ color: "var(--danger)", fontSize: 13 }}>
                {error}
              </p>
            )}
            <div
              className="row"
              style={{ justifyContent: "flex-end", gap: 8, marginTop: 18 }}
            >
              <button
                type="button"
                className="btn btn-ghost"
                onClick={closeEditor}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={confirmCrop}
                disabled={!image}
              >
                Use this crop
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
