import { centreText } from "./import-copy";

/** "SVD-MEL-000123 · Rajesh Kumar": many names are common, so the reference comes first. */
export function SevadarName({
  name,
  reference,
}: {
  name: string;
  reference: string | null | undefined;
}) {
  return (
    <strong>
      {reference && (
        // The space sits outside the span so accessible names keep it.
        <>
          <span className="import-choice__ref">{reference} ·</span>{" "}
        </>
      )}
      <span>{name}</span>
    </strong>
  );
}

/** Reads after the name and status, before the photo note. */
export function SevadarCentre({ name }: { name: string }) {
  return <span className="import-choice__centre"> {centreText(name)}</span>;
}
