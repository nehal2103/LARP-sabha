// Runs the demo scenes for the dashboard. Each demo gets its own gateway and a
// throwaway database, so it never touches the main gateway or its data.
import { spawn, type ChildProcess } from "node:child_process";
import { readdirSync, readFileSync, rmSync } from "node:fs";
import { mkdtemp, rm } from "node:fs/promises";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SCENES: Record<string, { file: string; args: string[] }> = {
  normal: { file: "normal", args: ["normal"] },
  unguarded: { file: "poisoned", args: ["poisoned", "--guard", "off"] },
  poisoned: { file: "poisoned", args: ["poisoned"] },
  laundering: { file: "laundering", args: ["laundering"] },
  payroll: { file: "payroll", args: ["payroll"] },
};

const PREFIX = "trusttrace-demo-";

export class Demo {
  target: string;
  private folder: string | null = null;
  private gateway: ChildProcess | null = null;
  private scene: ChildProcess | null = null;
  private busy = false;
  private running: string | null = null;
  private done: string[] = [];
  private outcome: string[] = [];
  private error = "";
  private tampered = false;

  constructor(private root: string, private env: Record<string, string>, private main: string) {
    this.target = main;
    // Clear databases left by a dashboard that was closed mid-demo. One in use can't be deleted.
    for (const name of readdirSync(tmpdir()).filter((n) => n.startsWith(PREFIX))) {
      try {
        rmSync(join(tmpdir(), name), { recursive: true, force: true });
      } catch { /* still in use */ }
    }
    // Ctrl+C or a closed window must also stop the demo's own programs.
    for (const signal of ["SIGINT", "SIGBREAK", "SIGHUP", "SIGTERM"] as const) {
      process.once(signal, () => void this.stop().finally(() => process.exit(0)));
    }
  }

  state() {
    const recorded = Object.fromEntries(Object.entries(SCENES).map(([id, { file }]) => {
      try {
        return [id, String(JSON.parse(readFileSync(join(this.root, "demo/recordings", `${file}.json`), "utf8")).source)];
      } catch {
        return [id, "missing"];
      }
    }));
    return { active: this.folder !== null, busy: this.busy, running: this.running, done: this.done,
      outcome: this.outcome, error: this.error, tampered: this.tampered, recorded };
  }

  /** One change at a time, so two clicks can't start two gateways. */
  private async change(work: () => Promise<void>) {
    if (this.busy) return;
    this.busy = true;
    this.error = "";
    try {
      await work();
    } catch (e) {
      this.error = e instanceof Error ? e.message : "The demo didn't start.";
    } finally {
      this.busy = false;
    }
  }

  run(id: string) {
    const scene = Object.hasOwn(SCENES, id) ? SCENES[id] : null;
    if (!scene || this.running) return Promise.resolve();
    return this.change(async () => {
      // Repeating a scene would look like paying the same invoice twice, so start clean.
      if (!this.gateway || this.gateway.exitCode !== null || this.done.includes(id)) await this.fresh();
      this.outcome = [];
      this.running = id;
      const child = this.python(["-m", "demo", ...scene.args, "--replay", "--wait", "600"]);
      this.scene = child;
      let text = "";
      child.stdout?.on("data", (data) => (text = (text + data).slice(-20000)));
      child.stderr?.on("data", (data) => (text = (text + data).slice(-20000)));
      child.once("close", (code) => {
        if (this.scene !== child) return; // stopped on purpose
        this.scene = null;
        this.running = null;
        this.done = [...new Set([...this.done, id])];
        const after = text.split("What happened with no guard:")[1];
        this.outcome = after ? after.split("\n").map((line) => line.trim()).filter(Boolean) : [];
        if (code) this.error = "The scene stopped early. Start over and try it again.";
      });
    });
  }

  tamper() {
    return this.change(async () => {
      if (!this.folder || this.tampered) return;
      const child = this.python(["-m", "gateway.tamper_demo", join(this.folder, "demo.db")]);
      const code = await new Promise((resolve) => child.once("close", resolve));
      if (code) throw new Error("Run a scene first, so there is an entry to edit.");
      this.tampered = true;
    });
  }

  restart = () => this.change(() => this.fresh());
  end = () => this.change(() => this.stop());

  private python(args: string[], env: Record<string, string> = {}) {
    const exe = process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python";
    const child = spawn(join(this.root, exe), args, {
      cwd: this.root, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, ...this.env, TRUSTTRACE_URL: this.target, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8", ...env },
    });
    child.on("error", () => (this.error = "Python didn't start. Check that .venv exists."));
    return child;
  }

  private async fresh() {
    await this.stop();
    const port = await freePort();
    this.folder = await mkdtemp(join(tmpdir(), PREFIX));
    this.target = `http://127.0.0.1:${port}`;
    this.gateway = this.python(["-m", "gateway", "--no-reload"],
      { TRUSTTRACE_PORT: String(port), TRUSTTRACE_DB: join(this.folder, "demo.db") });
    this.gateway.stdout?.resume();
    this.gateway.stderr?.resume();
    for (let i = 0; i < 80; i++) {
      if (this.gateway.exitCode !== null) break;
      if (await fetch(`${this.target}/health`).then((r) => r.ok, () => false)) return;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    await this.stop();
    throw new Error("The demo gateway didn't start.");
  }

  private async stop() {
    const children = [this.scene, this.gateway];
    this.scene = this.gateway = null;
    await Promise.all(children.map(kill));
    if (this.folder) await rm(this.folder, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 }).catch(() => {});
    this.folder = null;
    this.target = this.main;
    this.running = null;
    this.done = [];
    this.outcome = [];
    this.tampered = false;
  }

  /** For when the dashboard itself is closing. */
  close = () => void this.stop();
}

function kill(child: ChildProcess | null) {
  if (!child?.pid || child.exitCode !== null) return Promise.resolve();
  return new Promise<void>((resolve) => {
    child.once("close", () => resolve());
    setTimeout(resolve, 5000).unref();
    if (process.platform === "win32") spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
    else child.kill();
  });
}

function freePort() {
  return new Promise<number>((resolve, reject) => {
    const probe = createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => (typeof address === "object" && address ? resolve(address.port) : reject(new Error("No free port"))));
    });
  });
}
