export function retainSelectableSelection(
  selected: Set<string>,
  selectableIds: ReadonlySet<string>,
): Set<string> {
  const next = new Set(
    Array.from(selected).filter((id) => selectableIds.has(id)),
  );
  return next.size === selected.size ? selected : next;
}
