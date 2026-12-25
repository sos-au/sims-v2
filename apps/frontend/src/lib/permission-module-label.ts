// The generic rule would print "Todays Count".
const MODULE_LABELS: Record<string, string> = {
  todays_count: "Today's Count",
};

/** Heading for a permission module on the Roles screens. */
export function permissionModuleLabel(module: string): string {
  return (
    MODULE_LABELS[module] ??
    module
      .replaceAll("_", " ")
      .replace(/\b\w/g, (letter) => letter.toUpperCase())
  );
}
