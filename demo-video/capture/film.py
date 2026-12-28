"""Films every remaining shot by using the real app, and notes where things are on the page.

Run after build.py, with no server running on port 8030. Each stage backs up the database first:
    python film.py plan quizzes approval memory research
"""
import datetime as dt, json, os, pathlib, sqlite3, subprocess, sys, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).resolve().parent
APP, SHOTS = HERE.parent / "app-copy", HERE.parent / "public" / "shots"
PYTHON = os.environ["APP_PYTHON"]
BASE = "http://127.0.0.1:8030"
MODEL = "gemini-3.1-flash-lite"  # free, with a higher daily limit than the newer models
RECTS = SHOTS / "shots.json"

def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=20))

def start():
    env = {k: v for k, v in os.environ.items() if not k.startswith("LLM_")} | {"LLM_MODEL": MODEL}
    server = subprocess.Popen([PYTHON, "-m", "uvicorn", "backend.api:app", "--port", "8030"], cwd=APP, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(60):
        try:
            get("/health"); return server
        except OSError:
            time.sleep(0.3)
    raise SystemExit("the app did not start")

def backup(name):
    (HERE / "db").mkdir(exist_ok=True)
    src, dst = sqlite3.connect(APP / "tutor.db"), sqlite3.connect(HERE / "db" / f"before-{name}.db")
    src.backup(dst); dst.close(); src.close()

def idle(limit=400):
    end = time.time() + limit
    while time.time() < end:
        tasks = get("/state")["tasks"]
        if not any(t["status"] in ("pending", "running") for t in tasks):
            bad = [(t["kind"], t["concept"], t["error"]) for t in tasks if t["status"] == "failed" or t["used_fallback"]]
            if bad: raise SystemExit(f"cannot film backup material: {bad}")
            return
        time.sleep(2)
    raise SystemExit("still working after the time limit")

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=2, color_scheme="light")
    page.set_default_timeout(20000)
    rects = json.loads(RECTS.read_text()) if RECTS.exists() else {}

    def go(where):
        page.goto(f"{BASE}/?t={time.time()}#/{where}")
        page.wait_for_selector("main[data-view] > *")
        page.wait_for_timeout(1500)

    def shoot(name, full=True, **areas):
        """Save the page and the page position of each named area."""
        page.wait_for_timeout(700)
        page.screenshot(path=SHOTS / f"{name}.png", full_page=full)
        found = {}
        for key, selector in areas.items():
            box = page.locator(selector).first.evaluate("e => { const r = e.getBoundingClientRect(); return {x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height}; }")
            found[key] = {k: round(v) for k, v in box.items()}
        rects[name] = found
        RECTS.write_text(json.dumps(rects, indent=1))
        print("shot", name, found, flush=True)

    def answer(correct, quiz):
        for i, q in enumerate(quiz):
            pick = q["answer"] if correct else (q["answer"] + 1) % len(q["options"])
            page.locator(".option").nth(pick).click()
            page.wait_for_timeout(250)
            page.click(".quiz button[type=submit]")
            page.wait_for_timeout(600)
        page.wait_for_selector(".outcome")
        page.wait_for_timeout(1200)

    server = start()
    try:
        for stage in sys.argv[1:]:
            print("==", stage, flush=True)
            if stage != "plan": backup(stage)  # plan only looks; load.py keeps the finished state
            if stage == "plan":
                idle()
                s = get("/state")
                go("today")
                shoot("days", days=".days", now=".day.now", hero=".hero", last=".day.last")
                needs = {c["name"]: c["prereqs"] for c in s["concepts"]}
                depth = lambda n: 1 + max([depth(x) for x in needs[n] if x in needs], default=0)
                deep = max(s["concepts"], key=lambda c: depth(c["name"]))
                shoot("map", map=".map")
                page.hover(f'[data-k="node-{deep["id"]}"]')
                shoot("map-lit", map=".map", node=f'[data-k="node-{deep["id"]}"]')
                page.mouse.move(5, 5)
                # The clearest references to show; plan is filmed after two quizzes are passed, when all of it fits.
                topic = next((c for c in s["concepts"] if "Credit Assignment" in c["name"]), s["concepts"][0])
                go(f"learn/{topic['id']}")
                page.locator(".option").nth(topic["quiz"][0]["answer"]).click()
                shoot("lesson", article=".lesson", prose=".prose", quiz=".quiz", question=".question", tick=".quiz-foot .status", refs=".refs")
            elif stage == "quizzes":
                for topic in get("/state")["concepts"][:2]:
                    go(f"learn/{topic['id']}")
                    answer(True, topic["quiz"])
                    if topic is not None and "passed" not in rects:
                        shoot("passed", quiz=".quiz")
                go("today")
                end = time.time() + 120
                while time.time() < end:
                    busy = [t for t in get("/state")["tasks"] if t["status"] == "running"]
                    if busy: break
                    time.sleep(0.3)
                else:
                    raise SystemExit("nothing was running to interrupt")
                page.wait_for_timeout(900)
                shoot("working", progress=".progress", hero=".hero")
                server.kill(); server.wait()
                print("stopped the app during", busy[0]["kind"], busy[0]["concept"], flush=True)
                page.wait_for_function("document.body.classList.contains('offline')")
                shoot("offline", full=False, hero=".hero", progress=".progress")
                server = start()
                page.wait_for_function("!document.body.classList.contains('offline')")
                shoot("resumed", progress=".progress", hero=".hero")
                idle()
                go("report")
                shoot("report", agent="[aria-labelledby=agent-title]", recovered="[aria-labelledby=agent-title] .figures > div:nth-child(2)", hero=".hero")
            elif stage == "approval":
                idle()
                go("today")
                shoot("approval", needs="[aria-labelledby=needs-title]", card=".rows .row:has([data-k^=yes])", button="[data-k^=yes]")
                page.click("[data-k^=yes]")
                page.wait_for_selector("text=Calendar file saved")
                page.wait_for_timeout(5500)
                shoot("approved", needs="[aria-labelledby=needs-title]", saved=".rows .row:has(a[download])")
            elif stage == "memory":
                for _ in range(2):
                    page.click("[data-k=complete]") if page.locator("[data-k=complete]").count() else (go("today"), page.click("[data-k=complete]"))
                    page.wait_for_timeout(6000)
                idle()
                go("today")
                shoot("check-due", needs="[aria-labelledby=needs-title]", row=".rows .row", days=".days", now=".day.now")
                topic = next(c for c in get("/state")["concepts"] if c["check_due"])
                go(f"learn/{topic['id']}")
                shoot("check", quiz=".quiz", title=".lesson h1", question=".question")
                answer(False, topic["check_quiz"]["questions"])
                shoot("faded", quiz=".quiz", title=".lesson h1", score=".score")
                go("today")
                shoot("returned", focus="[aria-labelledby=focus-title]", row=f'[data-k="focus-{topic["id"]}"]', days=".days", hero=".hero")
                page.evaluate("document.documentElement.dataset.theme = 'dark'")
                shoot("returned-dark", hero=".hero", days=".days")
                page.evaluate("document.documentElement.dataset.theme = 'light'")
            elif stage == "research":
                go("research")
                page.fill("#r-topic", "language agents that learn from feedback")
                page.select_option("#r-weekday", "every")
                page.fill("#r-time", (dt.datetime.now() + dt.timedelta(seconds=75)).strftime("%H:%M"))
                shoot("research-form", form=".research-form", hero=".hero")
                page.click(".research-form button[type=submit]")
                page.wait_for_selector(".digest")
                end = time.time() + 420
                while time.time() < end:
                    runs = get("/digests")["digests"][0]["runs"]
                    if runs and runs[0]["status"] != "running": break
                    time.sleep(3)
                run = get("/digests")["digests"][0]["runs"][0]
                print(run["status"], run["trigger"], [(t["kind"], t["status"], t["retries"], t["used_fallback"]) for t in run["tasks"]], flush=True)
                go("research")
                shoot("research", card=".digest", run=".run summary", report=".report-text", steps=".steps", figures=".digest .figures")
    finally:
        server.kill()
        browser.close()
