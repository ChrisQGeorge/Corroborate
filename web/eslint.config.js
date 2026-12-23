// ESLint flat config, security-focused (docs/design/08-ai-code-risks.md AIR-08, AIR-19, AIR-20).
// Docker-only: tests/scripts/static/eslint.sh installs web/lint/ (pinned) next to a copy of web/ and runs it.
// Plugins resolve from node_modules, which the script symlinks to web/lint's install. Not runnable with the app's own node_modules.
import js from "@eslint/js";
import tseslint from "typescript-eslint";
import security from "eslint-plugin-security";
import noUnsanitized from "eslint-plugin-no-unsanitized";
import react from "eslint-plugin-react";
import globals from "globals";

const STORAGE = "/^(localStorage|sessionStorage)$/";

export default tseslint.config(
  { ignores: ["dist/**", "node_modules/**", "lint/**", "eslint.config.js", "vite.config.ts"] },
  js.configs.recommended,
  ...tseslint.configs.recommendedTypeChecked,
  security.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: {
      globals: { ...globals.browser },
      parserOptions: { project: "./tsconfig.eslint.json", tsconfigRootDir: import.meta.dirname },
    },
    plugins: { react, "no-unsanitized": noUnsanitized },
    settings: { react: { version: "19" } },
    rules: {
      // eslint-plugin-security ships its recommended set as warnings; promote all to errors (object-injection is re-demoted below)
      ...Object.fromEntries(Object.keys(security.configs.recommended.rules).map((k) => [k, "error"])),
      // XSS sinks (AIR-19)
      "react/no-danger": "error",
      "react/no-danger-with-children": "error",
      "react/jsx-no-target-blank": ["error", { enforceDynamicLinks: "always" }],
      "react/jsx-no-script-url": "error",
      "no-unsanitized/method": "error",
      "no-unsanitized/property": "error",
      // code injection
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-script-url": "error",
      "@typescript-eslint/no-implied-eval": "error",
      // swallowed errors (AIR-08)
      "no-empty": ["error", { allowEmptyCatch: false }],
      "no-unsafe-finally": "error",
      "@typescript-eslint/only-throw-error": "error",
      "@typescript-eslint/no-floating-promises": "error",
      // eslint-plugin-security is regex/heuristic: keep it on, but object-injection is noisy on typed code
      // (every obj[key]); it stays a warning so it is visible, and the rest of the plugin is error-level.
      "security/detect-object-injection": "warn",
      // Auth state lives in the oauth2-proxy session cookie. Nothing token-like belongs in web storage or JS-set cookies.
      "no-restricted-syntax": [
        "error",
        {
          selector: `CallExpression[callee.object.name=${STORAGE}][callee.property.name='setItem']`,
          message: "No web storage writes: sessions live in the oauth2-proxy HttpOnly cookie; never persist tokens in JS-readable storage.",
        },
        {
          selector: `CallExpression[callee.object.object.name='window'][callee.object.property.name=${STORAGE}][callee.property.name='setItem']`,
          message: "No web storage writes: sessions live in the oauth2-proxy HttpOnly cookie; never persist tokens in JS-readable storage.",
        },
        {
          selector: "AssignmentExpression[left.object.name='document'][left.property.name='cookie']",
          message: "Do not set cookies from JS: the session cookie is HttpOnly and set by oauth2-proxy.",
        },
      ],
    },
  },
);
