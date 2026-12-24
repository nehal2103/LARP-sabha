// The only way from the browser to the gateway. This server adds the manager key,
// so it answers only this dashboard and passes on only what the dashboard needs.
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import type { Connect, Plugin } from "vite";
import { Demo } from "./demo.ts";

const HOSTS = /^(127\.0\.0\.1|localhost)(:\d+)?$/;
const READS = /^\/v1\/(actions|approvals|audit)$/;
const DECIDE = /^\/v1\/approvals\/[\w-]+$/;

async function readBody(req: Connect.IncomingMessage) {
  let text = "";
  for await (const chunk of req) {
    text += chunk;
    if (text.length > 2000) throw new Error("Too large");
  }
  return text;
}

export function gateway(root: string, env: Record<string, string>): Plugin {
  const demo = new Demo(root, env, env.TRUSTTRACE_URL || "http://127.0.0.1:8000");
  const results = join(root, "evals/results/latest.json");

  const handle: Connect.NextHandleFunction = async (req, res, next) => {
    const url = req.url ?? "";
    const path = url.split("?")[0];
    if (!/^\/(v1|demo|benchmark\.json)(\/|$)/.test(path)) return next();
    const send = (status: number, body: string) => {
      res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
      res.end(body);
    };
    const refuse = (status: number, detail: string) => send(status, JSON.stringify({ detail }));

    // The custom header stops other websites; the host check stops look-alike addresses.
    if (!HOSTS.test(req.headers.host ?? "") || req.headers["x-trusttrace"] !== "dashboard") return refuse(403, "Not allowed");
    try {
      if (path === "/benchmark.json" && req.method === "GET") {
        return await readFile(results, "utf8").then((text) => send(200, text), () => refuse(404, "No benchmark results yet"));
      }
      if (path.startsWith("/demo")) {
        if (req.method === "POST") {
          const [, , action, scene] = path.split("/");
          if (action === "run") await demo.run(scene ?? "");
          else if (action === "tamper") await demo.tamper();
          else if (action === "restart") await demo.restart();
          else if (action === "end") await demo.end();
          else return refuse(404, "Not found");
        }
        return send(200, JSON.stringify(demo.state()));
      }
      const deciding = req.method === "POST" && DECIDE.test(path);
      if (!deciding && !(req.method === "GET" && READS.test(path))) return refuse(403, "Not allowed");
      const body = deciding ? await readBody(req) : undefined;
      const reply = await fetch(demo.target + url, {
        method: req.method, body, signal: AbortSignal.timeout(30000),
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${env.TRUSTTRACE_DASHBOARD_KEY}` },
      });
      send(reply.status, await reply.text());
    } catch {
      refuse(502, "The gateway isn't responding.");
    }
  };

  const attach = (server: { middlewares: Connect.Server; httpServer: { once(event: "close", run: () => void): unknown } | null }) => {
    server.middlewares.use(handle);
    server.httpServer?.once("close", demo.close);
  };
  return { name: "trusttrace-gateway", configureServer: attach, configurePreviewServer: attach };
}
