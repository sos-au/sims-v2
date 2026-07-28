import baseConfig from "./vitest.config";

const componentConfig = {
  ...baseConfig,
  test: {
    ...baseConfig.test,
    environment: "jsdom",
    include: ["src/**/*.test.tsx"],
    setupFiles: ["src/test/setup.ts"],
  },
};

export default componentConfig;
