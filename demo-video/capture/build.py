"""Films the new-plan form and live progress while the agent builds the real plan."""
import json, pathlib, time, urllib.request
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent
SHOTS = HERE.parent / "public" / "shots"
BASE = "http://127.0.0.1:8030"
state = lambda: json.load(urllib.request.urlopen(BASE + "/state", timeout=20))

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=2, color_scheme="light")
    page.goto(BASE)
    page.wait_for_selector(".plan-form")
    page.wait_for_timeout(800)
    page.screenshot(path=SHOTS / "form-empty.png")
    page.set_input_files("#pdf", HERE / "Reflexion.pdf")
    page.wait_for_selector(".drop.has-file")
    page.fill("#p-title", "Reflexion: Language Agents with Verbal Reinforcement Learning")
    page.fill("#p-hours", "4")
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(500)
    page.screenshot(path=SHOTS / "form-ready.png")
    page.click(".plan-form button[type=submit]")
    started, seen = time.time(), set()
    while time.time() - started < 1500:
        s = state()
        tasks = s["tasks"]
        done = sum(t["status"] in ("done", "failed") for t in tasks)
        for mark in (1, 6, 12, 18):
            if done >= mark and mark not in seen and done < len(tasks):
                seen.add(mark)
                page.wait_for_timeout(1500)
                page.screenshot(path=SHOTS / f"progress-{mark}.png")
        print(int(time.time() - started), done, len(tasks), [(t["kind"], t["concept"], t["retries"], t["error"]) for t in tasks if t["status"] == "running" or t["error"]], flush=True)
        if tasks and all(t["status"] in ("done", "failed", "skipped") for t in tasks):
            break
        time.sleep(6)
    page.wait_for_timeout(2500)
    page.screenshot(path=SHOTS / "today-full.png", full_page=True)
    browser.close()
