"""Records a real session in the app, one stage at a time, with no server running on port 8030:
    APP_PYTHON=... python walkthrough/record.py build plan learn recover report research memory finish
Each stage saves the screen as it changed, plus where the cursor was and what to look at, to walkthrough/raw/<stage>.
`build` starts from an empty app. The database is saved before every stage, so any stage can be filmed again with
    ... record.py --again <stage>
"""
import asyncio, base64, datetime as dt, json, math, os, pathlib, shutil, sqlite3, subprocess, sys, time, urllib.request
from playwright.async_api import async_playwright

HERE = pathlib.Path(__file__).resolve().parent
APP, RAW, DB = HERE.parent / "app-copy", HERE / "raw", HERE.parent / "app-copy" / "tutor.db"
PAPER = HERE.parent / "capture" / "Reflexion.pdf"
BASE, MODEL = "http://127.0.0.1:8030", "gemini-3.1-flash-lite"
FLAGS = ["--force-device-scale-factor=1.5", "--window-size=1306,813", "--use-angle=d3d11", "--enable-gpu-rasterization", "--ignore-gpu-blocklist"]

def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=20))

def start_app():
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLM_")} | {"LLM_MODEL": MODEL}
    app = subprocess.Popen([os.environ["APP_PYTHON"], "-m", "uvicorn", "backend.api:app", "--port", "8030"], cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            get("/health"); return app
        except OSError:
            time.sleep(0.25)
    raise SystemExit("the app did not start")

def copy_db(a, b):
    x, y = sqlite3.connect(a), sqlite3.connect(b); x.backup(y); y.close(); x.close()

class Take:
    """One stage being filmed."""
    def __init__(self, page, cdp, name):
        self.page, self.cdp, self.dir, self.events, self.frames = page, cdp, RAW / name, [], 0
        self.at = (980.0, 640.0)
        shutil.rmtree(self.dir, ignore_errors=True); self.dir.mkdir(parents=True)

    def note(self, kind, **more):
        self.events.append({"t": time.time(), "kind": kind, **more})

    async def roll(self):
        def on(e):
            name = f"{self.frames:06d}.jpg"; self.frames += 1
            (self.dir / name).write_bytes(base64.b64decode(e["data"]))
            self.events.append({"t": e["metadata"]["timestamp"], "kind": "frame", "file": name})
            asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]}))
        self.cdp.on("Page.screencastFrame", on)
        await self.page.mouse.move(*self.at)
        self.note("cursor", x=self.at[0], y=self.at[1])
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": 1920, "maxHeight": 1080, "everyNthFrame": 1})
        await self.rest(0.6)

    async def stop(self):
        await self.rest(0.4)
        self.note("end")
        where = await self.page.evaluate("[location.hash, scrollY]")
        (RAW / "place.json").write_text(json.dumps({"stage": self.dir.name, "hash": where[0], "scroll": where[1], "cursor": self.at}))
        await self.cdp.send("Page.stopScreencast"); await asyncio.sleep(0.4)
        self.events.sort(key=lambda e: e["t"])
        (self.dir / "events.json").write_text(json.dumps(self.events))
        print("filmed", self.dir.name, self.frames, "frames", round(self.events[-1]["t"] - self.events[0]["t"], 1), "s", flush=True)

    async def rest(self, seconds):
        await asyncio.sleep(seconds)

    def step(self, text, note=None):
        self.note("step", text=text, note=note)

    async def look(self, target=None, pad=30):
        """Ask the camera to frame something, or the whole window when nothing is given."""
        box = await self.box(target) if isinstance(target, str) else None
        self.note("look", box=box, pad=pad)

    async def box(self, target):
        return await self.page.locator(target).first.evaluate("e => { const r = e.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }")

    async def move(self, x, y):
        (x0, y0), far = self.at, math.dist(self.at, (x, y))
        seconds = min(1.1, 0.35 + far / 1100); begun = time.time()
        bend = min(40, far * 0.08)
        while True:
            k = min(1, (time.time() - begun) / seconds); s = k * k * k * (k * (6 * k - 15) + 10)
            px, py = x0 + (x - x0) * s, y0 + (y - y0) * s - bend * math.sin(math.pi * s)
            await self.page.mouse.move(px, py); self.note("cursor", x=round(px, 1), y=round(py, 1))
            if k >= 1: break
            await asyncio.sleep(0.008)
        self.at = (x, y)

    async def to(self, target, dx=0.5, dy=0.5):
        x, y, w, h = await self.box(target)
        await self.move(x + w * dx, y + h * dy)

    async def click(self, target, dx=0.5, dy=0.5):
        await self.to(target, dx, dy); await self.rest(0.22)
        self.note("press"); await self.page.mouse.down(); await self.rest(0.09); await self.page.mouse.up()
        await self.rest(0.35)

    async def scroll(self, target, top=110):
        """Glide the page until the target sits `top` pixels from the top."""
        await self.page.evaluate("""([target, top]) => new Promise((done) => {
          const from = scrollY, max = document.documentElement.scrollHeight - innerHeight;
          const to = Math.max(0, Math.min(max, typeof target === 'number' ? target : from + document.querySelector(target).getBoundingClientRect().top - top));
          const time = Math.min(1600, 500 + Math.abs(to - from) * 1.1), begun = performance.now();
          const move = (now) => { const k = Math.min(1, (now - begun) / time); scrollTo({ top: from + (to - from) * k * k * k * (k * (6 * k - 15) + 10), behavior: 'instant' }); k < 1 ? requestAnimationFrame(move) : done(); };
          requestAnimationFrame(move); })""", [target, top])
        await self.rest(0.25)

    async def until(self, check, limit=420, every=0.4):
        end = time.time() + limit
        while time.time() < end:
            try:
                if check(): return
            except OSError: pass
            await self.rest(every)
        raise SystemExit("waited too long")

    async def answer(self, quiz, right):
        for i, q in enumerate(quiz):
            pick = q["answer"] if right else (q["answer"] + 1) % len(q["options"])
            await self.rest(1.1 if i == 0 else 0.6)
            if i == 1: self.note("fast", seconds=2.4)  # the first question shows how it works
            await self.click(f".option:nth-of-type({pick + 1})", dx=0.3); await self.rest(0.3)
            await self.click(".quiz button[type=submit]"); await self.rest(0.4)
        self.note("normal"); await self.page.wait_for_selector(".outcome")

def working():
    return any(t["status"] in ("pending", "running") for t in get("/state")["tasks"])

def check_real():
    bad = [(t["kind"], t["concept"], t["error"]) for t in get("/state")["tasks"] if t["status"] == "failed" or t["used_fallback"]]
    if bad: raise SystemExit(f"backup material, cannot be filmed: {bad}")

async def build(t):
    p = t.page
    t.step("Add a research paper and a deadline"); await t.look(); await t.rest(1.2)
    await t.look(".welcome .surface", 40)
    async with p.expect_file_chooser() as chooser:
        await t.click(".drop")
    await (await chooser.value).set_files(PAPER)
    await p.wait_for_selector(".drop.has-file"); await t.rest(1.0)
    await t.click("#p-hours", dx=0.4); await p.keyboard.press("Control+A"); await t.rest(0.2); await p.keyboard.type("6"); await t.rest(0.5)
    await t.click(".plan-form button[type=submit]")
    t.step("The agent works out what you need to learn", "Sped up"); await t.look()
    await t.move(1130, 600)
    await t.until(lambda: get("/state")["concepts"]); await t.rest(1.5)
    t.step("Then it prepares every lesson in the background", "Sped up")
    t.note("fast", seconds=6.0); await t.until(lambda: not working(), 2400, 1); t.note("normal")
    check_real(); await t.rest(1.2)

async def plan(t):
    o = get("/state")["objective"]; short = o["shortfall_hours"]
    if short:
        t.step("It warns you when time is too short"); await t.look(); await t.rest(0.3)
        warning = '.rows .row:has-text("does not fit before the deadline"):not(:has([data-k^=yes]))'
        await t.scroll("#focus-title", 420); await t.look(warning, 60); await t.to(warning, dx=0.35); await t.rest(1.5); await t.look()
        t.step("Move the deadline, and it plans again"); await t.scroll(".days-wrap", 130)
        await t.click("[data-k=deadline]"); await t.rest(0.4)
        await t.click("#deadline-days", dx=0.3); await t.page.keyboard.press("Control+A"); await t.rest(0.2)
        await t.page.keyboard.type(str(o["deadline_day"] + math.ceil(short / o["hours_per_day"]))); await t.rest(0.5)
        await t.click("#sheet button[type=submit]"); await t.until(lambda: not get("/state")["objective"]["shortfall_hours"], 20)
        await t.move(1215, 560); await t.rest(2.0)
    t.step("Topics are ordered by what builds on what"); await t.look(); await t.scroll(".map", 190); await t.look(".map", 24)
    names = {c["name"]: c for c in get("/state")["concepts"]}
    depth = lambda n: 1 + max([depth(x) for x in names[n]["prereqs"] if x in names], default=0)
    deepest = max(names.values(), key=lambda c: depth(c["name"]))
    await t.to(f'[data-k="node-{deepest["id"]}"]', dy=0.8); await t.rest(1.9); await t.look()
    t.step("It asks before it saves anything"); await t.scroll("#needs-title", 170); await t.look(".rows .row:has([data-k^=yes])", 24); await t.rest(1.1)
    await t.click("[data-k^=yes]", dy=0.75); await t.page.wait_for_selector("text=ready to import")
    await t.look(); await t.scroll("#needs-title", 200); await t.rest(1.7)

async def learn(t):
    first = get("/state")["today"][0]["name"]; topic = next(c for c in get("/state")["concepts"] if c["name"] == first)
    await t.look(); t.step("Open a topic and read the lesson"); await t.scroll("#focus-title", 330)
    await t.click(f'[data-k="focus-{topic["id"]}"]', dx=0.2); await t.rest(1.9)
    t.step("Take the quiz, checked against the paper"); await t.scroll(".quiz", 95); await t.look(".quiz", 26)
    await t.answer(topic["quiz"], True); await t.look(); await t.scroll(".quiz", 230); await t.rest(1.5)

async def recover(t):
    """Passing the quiz has just queued background work, so there is something real to interrupt."""
    global app
    await t.look(); t.step("We stop the server in the middle of a task")
    await t.until(lambda: any(x["status"] == "running" for x in get("/state")["tasks"]), 60, 0.1); await t.rest(0.8)
    app.kill(); app.wait(); t.note("server stopped")
    await t.page.wait_for_function("document.body.classList.contains('offline')"); await t.rest(1.7)
    app = start_app(); t.step("It starts again and carries on by itself")
    await t.page.wait_for_function("!document.body.classList.contains('offline')"); await t.rest(0.8)
    t.note("fast", seconds=1.8); await t.until(lambda: not working(), 200, 0.5); t.note("normal"); check_real(); await t.rest(1.1)

async def memory(t):
    await t.look(); t.step("Two study days later", "Days fast-forwarded for the demo"); await t.scroll("#focus-title", 330)
    for _ in range(2):
        await t.click("[data-k=complete]"); await t.rest(0.9)
    topic = next(c for c in get("/state")["concepts"] if c["check_due"])
    t.step("The agent checks that you still remember"); await t.scroll("#needs-title", 260); await t.rest(0.6)
    await t.click('.row:has-text("Memory check") .button'); await t.rest(0.3); await t.scroll(".quiz", 95); await t.look(".quiz", 26)
    await t.answer(topic["check_quiz"]["questions"], False); await t.scroll(0); await t.look(".outcome", 40); await t.rest(2.0); await t.look()
    t.step("Forgotten topics go back into the plan"); await t.click('#nav a[data-view="today"]')
    await t.scroll("#focus-title", 260); await t.look(".rows:has(.link-row)", 40); await t.to(f'[data-k="focus-{topic["id"]}"]', dx=0.3, dy=0.75); await t.rest(1.8)

async def report(t):
    await t.look(); t.step("See how ready you are"); await t.click('#nav a[data-view="report"]'); await t.rest(1.8)
    await t.scroll("#topics-title", 120); await t.rest(1.1)
    t.step("And how the agent did"); await t.scroll("[aria-labelledby=agent-title]", 260); await t.look("[aria-labelledby=agent-title]", 40)
    await t.to("[aria-labelledby=agent-title] .figures > div:nth-child(2)", dx=0.75, dy=0.45); await t.rest(2.0)

async def research(t):
    p = t.page
    await t.look(); t.step("Schedule a search for new papers"); await t.rest(0.3)
    await t.click("#r-topic", dx=0.2); await p.keyboard.type("language agents that learn from feedback", delay=24); await t.rest(0.2)
    await t.to("#r-weekday"); await p.select_option("#r-weekday", "every"); await t.rest(0.3)
    if dt.datetime.now().second > 40: await asyncio.sleep(61 - dt.datetime.now().second)
    await t.click("#r-time", dx=0.2); await p.fill("#r-time", (dt.datetime.now() + dt.timedelta(minutes=1)).strftime("%H:%M")); await t.rest(0.3)
    await t.click(".research-form button[type=submit]"); await p.wait_for_selector(".digest"); await t.scroll(".digest", 130); await t.rest(0.8)
    t.step("At that time, it starts by itself", "Wait shortened"); t.note("fast", seconds=2.4)
    newest = lambda: (get("/digests")["digests"][0]["runs"] or [None])[0]
    await t.until(newest, 150); await t.until(lambda: newest()["status"] != "running", 400); t.note("normal")
    run = newest(); print(run["status"], run["trigger"], [(x["kind"], x["status"], x["used_fallback"]) for x in run["tasks"]], flush=True)
    await t.rest(0.6); t.step("Then it writes the report"); await t.scroll(".report-text", 120); await t.rest(1.6); await t.scroll(".report-text h4", 150); await t.rest(1.9)

async def finish(t):
    await t.look(); t.step("Light, dark, or matching your device"); await t.rest(0.4)
    await t.click('.theme label:has(input[value=dark])'); await t.rest(1.8)

STAGES = {f.__name__: (f, view) for f, view in ((build, ""), (plan, "today"), (learn, "today"), (recover, "today"), (report, "today"), (research, "research"), (memory, "today"), (finish, "today"))}

async def main():
    global app
    names = sys.argv[1:]; again = names[0] == "--again"; names = names[1:] if again else names
    saved = RAW / "db"; saved.mkdir(parents=True, exist_ok=True)
    for name in names:
        if name == "build": [f.unlink() for f in APP.glob("tutor.db*")]
        elif again: copy_db(saved / f"{name}.db", DB)
        else: copy_db(DB, saved / f"{name}.db")
        app = start_app()
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(channel="msedge", args=FLAGS)
                context = await browser.new_context(no_viewport=True, color_scheme="light"); page = await context.new_page(); page.set_default_timeout(25000)
                film, view = STAGES[name]
                await page.goto(f"{BASE}/#/{view}"); await page.wait_for_selector(".hero, .welcome, .learn")
                if name != "recover": await page.wait_for_timeout(1500)
                size = await page.evaluate("[innerWidth, innerHeight, devicePixelRatio]"); assert size == [1280, 720, 1.5], size
                take = Take(page, await context.new_cdp_session(page), name)
                place = json.loads((RAW / "place.json").read_text()) if (RAW / "place.json").exists() else {}
                order = list(STAGES); before = order[order.index(name) - 1] if name != "build" else None
                if place.get("stage") == before:  # carry on where the last stage stopped
                    take.at = tuple(place["cursor"])
                    if place["hash"].startswith(f"#/{view}"): await page.evaluate("y => scrollTo(0, y)", place["scroll"])
                await take.roll(); await film(take); await take.stop(); await browser.close()
        finally:
            app.kill(); app.wait()

asyncio.run(main())
