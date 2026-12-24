import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Connect, type Plugin } from "vite";

const root = fileURLToPath(new URL("..", import.meta.url));
const results = fileURLToPath(new URL("../evals/results/latest.json", import.meta.url));

// This server adds the manager key to requests, so it must only pass on what the
// dashboard needs. The custom header stops other websites from sending approvals.
const guard: Connect.NextHandleFunction = async (req, res, next) => {
  const path = (req.url ?? "").split("?")[0];
  const send = (status: number, body: string) => {
    res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
    res.end(body);
  };
  if (path === "/benchmark.json") {
    try {
      return send(200, await readFile(results, "utf8"));
    } catch {
      return send(404, '{"detail":"No benchmark results yet"}');
    }
  }
  if (path.startsWith("/v1")) {
    const allowed =
      (req.method === "GET" && /^\/v1\/(actions|approvals|audit)$/.test(path)) ||
      (req.method === "POST" && /^\/v1\/approvals\/[\w-]+$/.test(path));
    if (!allowed || req.headers["x-trusttrace"] !== "dashboard") return send(403, '{"detail":"Not allowed"}');
  }
  next();
};

const gatewayGuard: Plugin = {
  name: "gateway-guard",
  configureServer: (server) => void server.middlewares.use(guard),
  configurePreviewServer: (server) => void server.middlewares.use(guard),
};

export default defineConfig(({ mode, command, isPreview }) => {
  const env = loadEnv(mode, root, "TRUSTTRACE_");
  const key = env.TRUSTTRACE_DASHBOARD_KEY;
  if (!key && (command === "serve" || isPreview)) {
    throw new Error("TRUSTTRACE_DASHBOARD_KEY is missing. Run: python -m gateway.make_env");
  }
  const proxy = {
    "/v1": {
      target: env.TRUSTTRACE_URL || "http://127.0.0.1:8000",
      headers: { Authorization: `Bearer ${key}` },
    },
  };
  return {
    plugins: [react(), gatewayGuard],
    server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
    preview: { host: "127.0.0.1", port: 5173, strictPort: true, proxy },
  };
});
