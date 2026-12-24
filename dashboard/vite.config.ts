import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";
import { gateway } from "./server/guard.ts";

const root = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig(({ mode, command, isPreview }) => {
  const env = loadEnv(mode, root, "TRUSTTRACE_");
  if (!env.TRUSTTRACE_DASHBOARD_KEY && (command === "serve" || isPreview)) {
    throw new Error("TRUSTTRACE_DASHBOARD_KEY is missing. Run: python -m gateway.make_env");
  }
  const address = { host: "127.0.0.1", port: 5173, strictPort: true };
  return { plugins: [react(), gateway(root, env)], server: address, preview: address };
});
