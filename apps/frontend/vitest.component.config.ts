import baseConfig from "./vitest.config";

const baseCoverage = baseConfig.test?.coverage ?? {};
const componentConfig = {
  ...baseConfig,
  test: {
    ...baseConfig.test,
    environment: "jsdom",
    include: ["src/**/*.test.tsx"],
    setupFiles: ["src/test/setup.ts"],
    coverage: {
      ...baseCoverage,
      exclude: [
        ...(baseCoverage.exclude ?? []),
        "src/lib/**",
        "src/components/primitives.tsx",
        "src/components/ui/**",
      ],
      thresholds: {
        lines: 40,
        functions: 55,
        branches: 19,
        statements: 40,
      },
    },
  },
};

export default componentConfig;
