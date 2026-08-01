import path from "node:path";

import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
    coverage: {
      provider: "v8",
      reporter: ["text", "json-summary", "lcov"],
      exclude: ["**/*.test.ts", "**/*.test.tsx", "src/test/**"],
      thresholds: {
        lines: 40,
        functions: 60,
        branches: 19,
        statements: 40,
      },
    },
  },
});
