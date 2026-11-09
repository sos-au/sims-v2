/**
 * A refusal from the QR image route with its HTTP status kept, so the card
 * view can tell "no QR code was printed" (404) from a failure worth retrying.
 */
export class QrImageError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "QrImageError";
    this.status = status;
  }
}
