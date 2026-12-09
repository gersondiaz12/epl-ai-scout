import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { OPERATOR_SECTIONS } from "@/lib/operator-sections";

/**
 * Static guards for the operator console. Hiding links from scouts isn't
 * security, and a layout's check doesn't re-run on client navigation, so
 * every page and every server action under app/operator must call
 * requireOperator() itself. These read the source, so a new page or action
 * without the check fails here.
 */

const ROOT = fileURLToPath(new URL("../app/operator", import.meta.url));

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const all = files(ROOT);
const read = (path: string) => readFileSync(path, "utf8");

describe("operator console guards", () => {
  it("has a page for every nav section", () => {
    const pages = all
      .filter((f) => f.endsWith("page.tsx"))
      .map((f) => `/operator/${relative(ROOT, f).replaceAll("\\", "/")}`.replace(/\/?page\.tsx$/, ""));
    for (const s of OPERATOR_SECTIONS) expect(pages).toContain(s.href);
  });

  it("every page and the layout call requireOperator", () => {
    const guarded = all.filter((f) => /(page|layout)\.tsx$/.test(f));
    expect(guarded.length).toBeGreaterThanOrEqual(OPERATOR_SECTIONS.length + 1);
    for (const f of guarded) {
      expect(read(f), relative(ROOT, f)).toMatch(/await requireOperator\(/);
    }
  });

  it("every exported server action calls requireOperator before anything else", () => {
    const actionFiles = all.filter((f) => read(f).trimStart().startsWith('"use server"'));
    expect(actionFiles.length).toBeGreaterThan(0);
    for (const f of actionFiles) {
      const src = read(f);
      // Each exported function's body must open with the role check.
      const bodies = [...src.matchAll(/export (?:async )?function (\w+)\([^)]*\)[^{]*\{\s*([^\n]*)/g)];
      expect(bodies.length, relative(ROOT, f)).toBeGreaterThan(0);
      for (const [, name, first] of bodies) {
        expect(first, `${relative(ROOT, f)}: ${name}`).toMatch(/^await requireOperator\(/);
      }
      // No other kind of export (e.g. an arrow function) that could skip the pattern above.
      expect(src).not.toMatch(/export (?:const|let|default)\b/);
    }
  });
});
