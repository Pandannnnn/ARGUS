/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Read without Node type definitions (this config runs in Node; the app never sees it).
const nodeEnv =
  (globalThis as { process?: { env: Record<string, string | undefined> } })
    .process?.env ?? {};

export default defineConfig({
  plugins: [react()],
  server: {
    // ARGUS_API_URL points the dev server at another backend (e.g. a SITL console run).
    proxy: { "/api": nodeEnv.ARGUS_API_URL ?? "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.tsx"],
  },
});
