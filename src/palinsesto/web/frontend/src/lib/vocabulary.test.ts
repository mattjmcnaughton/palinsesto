import { readFileSync, readdirSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import { expect, it } from "vitest";

// The words CONTEXT.md retired. Screens say Session, Lineup, Library, Album,
// Played, History, Rules, Order and Sent instead.
const RETIRED =
  /\b(log ?book|program log|weekly log|the log|logged|daily mix|your mix|mixtape|aircheck|ratings book|meter bridge|air order|on air|aired|show sheet|prep sheet|crate|sleeve|catalog|patched|unpatch\w*|rotation|currents|recurrents|gold|records?|keep the artist|kept artists?|neutral)\b/i;

// The agent's retired name. Lowercase "producer" is a stored role and
// interface value, and a record producer is still a producer.
const RETIRED_NAMES = /\bProducers?\b/;

const SRC = join(__dirname, "..");
const files = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((f) =>
    f.isDirectory()
      ? files(join(dir, f.name))
      : /\.tsx?$/.test(f.name) && !/\.test\./.test(f.name)
        ? [join(dir, f.name)]
        : [],
  );

/** Every string a screen can show: JSX text and string or template literals,
 *  leaving out imports and class names. */
function strings(path: string): string[] {
  const source = ts.createSourceFile(path, readFileSync(path, "utf8"), ts.ScriptTarget.Latest);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isImportDeclaration(node)) return;
    if (ts.isJsxAttribute(node) && node.name.getText(source) === "className") return;
    if (ts.isJsxText(node) || ts.isStringLiteralLike(node) || ts.isTemplateLiteralToken(node))
      found.push(node.text);
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

it("screens use no retired word", () => {
  const screens = ["components", "features", "lib", "routes", "stories"].flatMap((d) =>
    files(join(SRC, d)),
  );
  const hits = screens.flatMap((path) =>
    strings(path)
      .filter((text) => RETIRED.test(text) || RETIRED_NAMES.test(text))
      .map((text) => `${relative(SRC, path)}: ${text.trim()}`),
  );
  expect(hits).toEqual([]);
});

it("screens show no costs", () => {
  const screens = ["components", "features", "routes"].flatMap((d) => files(join(SRC, d)));
  // A dollar amount, literal or interpolated, or a word about spending.
  const COST = /\$(\d|$)|\b(costs?|spen[dt]|spending|price)\b/i;
  const hits = screens.flatMap((path) =>
    strings(path)
      .filter((text) => COST.test(text))
      .map((text) => `${relative(SRC, path)}: ${text.trim()}`),
  );
  expect(hits).toEqual([]);
});
