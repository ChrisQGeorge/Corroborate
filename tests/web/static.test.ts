import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// vitest runs from the web package root (see vite.config.ts), so cwd is web/.
const read = (p: string) => readFileSync(resolve(process.cwd(), p), "utf8");

// CSP is script-src 'self'; style-src 'self' (vite.config.ts). Inline code would be blocked in prod.
describe("CSP-friendliness of the shell", () => {
  it("index.html has no inline script bodies or style attributes", () => {
    const html = read("index.html");
    expect(html).not.toMatch(/<script(?![^>]*\bsrc=)[^>]*>\s*\S/);
    expect(html).not.toMatch(/<style[\s>]/);
    expect(html).not.toMatch(/\sstyle=/);
  });
  it("source does not use dangerouslySetInnerHTML or browser storage for auth", () => {
    const src = read("src/App.tsx");
    expect(src).not.toMatch(/dangerouslySetInnerHTML/);
    expect(src).not.toMatch(/localStorage|sessionStorage/);
  });
});
