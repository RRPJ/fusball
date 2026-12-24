import js from "@eslint/js";
import globals from "globals";

export default [
  {
    files: ["app/static/js/**/*.js", "tests/**/*.js"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "script",
      globals: {
        ...globals.browser,
      },
    },
    rules: {
      ...js.configs.recommended.rules,
      "no-unused-vars": [
        "error",
        {
          argsIgnorePattern: "^_",
          caughtErrorsIgnorePattern: "^_",
        },
      ],
    },
  },
  {
    files: ["app/static/js/login.js"],
    languageOptions: {
      globals: {
        Clerk: "readonly",
        LOGIN_NEXT: "readonly",
      },
    },
  },
  {
    files: ["app/static/js/phone.js"],
    languageOptions: {
      globals: {
        Clerk: "readonly",
        AUTH_MODE: "readonly",
      },
    },
  },
];
