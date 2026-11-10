import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const HERE = fileURLToPath(import.meta.url);
const SRC = path.resolve(path.dirname(HERE), "../..");
const MAX_DEPTH = 12;
// A screen link such as `/id-cards/${id}` or "/id-cards/row-1". API paths
// under /api/v1/, imports from components/id-cards/ and the bare "/id-cards/"
// prefix check are not links.
const CARD_PAGE_LINK =
  /(?<!api\/v1|components)\/id-cards\/(?:\$\{|[\w-]|["'`]\s*\+)/;

function sourceFiles(dir: string, depth = 0): string[] {
  if (depth > MAX_DEPTH) throw new Error(`Folder too deep: ${dir}`);
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return sourceFiles(full, depth + 1);
    return /\.(ts|tsx)$/.test(entry.name) ? [full] : [];
  });
}

describe("separate card page", () => {
  it("no longer exists", () => {
    expect(existsSync(path.join(SRC, "app", "(app)", "id-cards", "[id]"))).toBe(
      false,
    );
  });

  it("has no link left anywhere in src", () => {
    const offenders = sourceFiles(SRC)
      .filter((file) => file !== HERE)
      .filter((file) => CARD_PAGE_LINK.test(readFileSync(file, "utf8")))
      .map((file) => path.relative(SRC, file));
    expect(offenders).toEqual([]);
  });
});
