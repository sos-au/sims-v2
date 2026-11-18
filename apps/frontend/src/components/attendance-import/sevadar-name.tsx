import { homeCentreText } from "./import-copy";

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

/** Only for a sevadar whose home centre is not this centre; it reads after the name and status. */
export function HomeCentre({ name }: { name: string | null | undefined }) {
  if (!name) return null;
  return <span className="import-choice__home"> {homeCentreText(name)}</span>;
}
