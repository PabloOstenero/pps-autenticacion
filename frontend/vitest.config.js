import { defineConfig, mergeConfig } from "vitest/config";
import viteConfig from "./vite.config.js";

// Tests unitarios del frontend (Vitest + jsdom).
// La cobertura se mide sobre la lógica (cliente HTTP, tokens, stores, router y
// avisos); las vistas .vue se prueban de extremo a extremo con Playwright.
export default mergeConfig(
  viteConfig,
  defineConfig({
    test: {
      environment: "jsdom",
      include: ["tests/**/*.test.js"],
      restoreMocks: true,
      reporters: ["default", "junit"],
      outputFile: { junit: "test-results/junit.xml" },
      coverage: {
        provider: "v8",
        include: ["src/**/*.js"],
        exclude: ["src/main.js"],
        reporter: ["text", "html", "json-summary", "cobertura"],
        reportsDirectory: "coverage",
        thresholds: { lines: 90, functions: 90, branches: 85, statements: 90 },
      },
    },
  }),
);
