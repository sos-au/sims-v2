import { useState, useRef, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { QRCodeSVG } from "qrcode.react";
import { useMutation } from "@tanstack/react-query";
import { ActionButton as Button } from "@/components/ui/material-controls";
import type { PrashadEvent, PrashadPass } from "@/lib/api-types";
import api from "@/lib/api";
import { dayLabel, errorText } from "./shared";
import styles from "./prashad.module.css";

export function PrintPasses({
  session,
  tour,
  passes,
  close,
}: {
  session: PrashadEvent;
  tour: string;
  passes: PrashadPass[];
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  const cards = passes.map((p) => (
    <article key={p.code} className={styles.pass}>
      <div>
        <small>{tour}</small>
        <h3>{session.name}</h3>
        <p>{dayLabel(session.day)}</p>
        <strong>{p.name}</strong>
        <small>{p.kind}</small>
      </div>
      <QRCodeSVG value={p.code} size={100} marginSize={3} />
    </article>
  ));
  return createPortal(
    <>
      <dialog
        aria-label="Print Prashad passes"
        className={styles.preview}
        ref={dialog}
        onCancel={close}
      >
        <div className={styles.actions}>
          <Button onClick={() => window.print()} className="btn btn-primary">
            Print {passes.length} {passes.length === 1 ? "pass" : "passes"}
          </Button>
          <Button onClick={close}>Close</Button>
        </div>
        <div className={styles.cards}>{cards}</div>
      </dialog>
      <div className={styles.paper} aria-hidden="true">
        {cards}
      </div>
    </>,
    document.body,
  );
}

type Detector = {
  detect: (video: HTMLVideoElement) => Promise<{ rawValue: string }[]>;
};
function Camera({
  found,
  stop,
}: {
  found: (value: string) => void;
  stop: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let stream: MediaStream | undefined,
      timer: number | undefined,
      disposed = false;
    function release() {
      stream?.getTracks().forEach((track) => track.stop());
    }
    async function start() {
      try {
        const Reader = (
          window as Window & {
            BarcodeDetector?: new (opts: { formats: string[] }) => Detector;
          }
        ).BarcodeDetector;
        if (!Reader) throw new Error();
        const reader = new Reader({ formats: ["qr_code"] });
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
          audio: false,
        });
        const el = video.current;
        if (disposed || !el) {
          release();
          return;
        }
        el.srcObject = stream;
        await el.play();
        async function read() {
          if (disposed || !video.current) return;
          try {
            const [code] = await reader.detect(video.current);
            if (disposed) return;
            if (code) {
              release();
              found(code.rawValue);
              return;
            }
            timer = window.setTimeout(read, 250);
          } catch {
            release();
            if (!disposed) setFailed(true);
          }
        }
        await read();
      } catch {
        release();
        if (!disposed) setFailed(true);
      }
    }
    void start();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      release();
    };
  }, [found]);
  return (
    <div>
      {failed ? (
        <p role="alert">
          Camera scanning is unavailable. Use a USB scanner or search by name.
        </p>
      ) : (
        <video className={styles.video} ref={video} muted playsInline />
      )}
      <Button onClick={stop}>Close camera</Button>
    </div>
  );
}

export function Scan({
  url,
  onStart,
  onResult,
}: {
  url: string;
  onStart: () => void;
  onResult: (id: string) => void;
}) {
  const [camera, setCamera] = useState(false);
  const scan = useMutation({
    onMutate: onStart,
    mutationFn: async (code: string) =>
      (await api.post<string>(url + "/scan", { code })).data,
    onSuccess: onResult,
  });
  const { mutate } = scan;
  const found = useCallback(
    (value: string) => {
      setCamera(false);
      mutate(value);
    },
    [mutate],
  );
  return (
    <>
      <form
        className={styles.scan}
        onSubmit={(e) => {
          e.preventDefault();
          const input = e.currentTarget.elements.namedItem(
            "pass",
          ) as HTMLInputElement;
          const code = input.value.trim();
          input.value = "";
          if (code && !scan.isPending) found(code);
        }}
      >
        <input
          aria-label="Scan pass"
          name="pass"
          autoComplete="off"
          placeholder="Scan a Prashad pass or SIMS card"
          required
        />
        <Button
          type="submit"
          className="btn btn-primary"
          disabled={scan.isPending}
        >
          Find pass
        </Button>
        <Button
          type="button"
          disabled={scan.isPending}
          onClick={() => {
            onStart();
            setCamera(true);
          }}
        >
          Camera
        </Button>
      </form>
      {camera && <Camera found={found} stop={() => setCamera(false)} />}
      {scan.isError && <p role="alert">{errorText(scan.error)}</p>}
    </>
  );
}
