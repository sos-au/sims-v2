/** A sevadar's status in words; anything but Active also gets a ruled label. */
export function SevadarStatus({ status }: { status: string }) {
  const active = status === "Active";
  return (
    <span
      className={
        active ? "import-status" : "import-status import-status--attention"
      }
    >
      {status}
    </span>
  );
}
