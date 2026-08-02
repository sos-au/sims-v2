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
      exclude: [...(baseCoverage.exclude ?? []), "src/lib/utils.ts"],
    },
  },
};

export default componentConfig;
