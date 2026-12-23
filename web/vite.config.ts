/// <reference types="vitest/config" />
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));

// No inline scripts/styles: CSP is script-src 'self'; style-src 'self'.
export default defineConfig({
  plugins: [react()],
  build: { assetsInlineLimit: 0, modulePreload: { polyfill: false }, sourcemap: false },
  // Tests live outside the package (../tests/web) so the web image build context stays tiny.
  // Bare imports from there would not find web/node_modules, so point them back explicitly.
  resolve: {
    alias: {
      "@src": here("./src"),
      "@testing-library/react": here("./node_modules/@testing-library/react"),
      "@testing-library/dom": here("./node_modules/@testing-library/dom"),
      "@testing-library/jest-dom/vitest": here("./node_modules/@testing-library/jest-dom/dist/vitest.mjs"),
      react: here("./node_modules/react"),
      "react-dom": here("./node_modules/react-dom"),
    },
  },
  server: { fs: { allow: [here("."), here("../tests/web")] } },
  test: {
    environment: "jsdom",
    include: ["../tests/web/**/*.test.{ts,tsx}"],
    setupFiles: ["../tests/web/setup.ts"],
    globals: false,
    restoreMocks: true,
  },
});
