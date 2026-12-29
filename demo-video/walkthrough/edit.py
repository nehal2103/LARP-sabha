"""Turns the raw stages into an edit: which picture, cursor position and camera area each video frame shows.
Writes walkthrough/public/ and walkthrough/src/edit.json. Run after record.py, then render (see README.md)."""
import bisect, json, pathlib, shutil

HERE = pathlib.Path(__file__).resolve().parent
RAW, PUBLIC = HERE / "raw", HERE / "public"
STAGES = ["build", "plan", "learn", "recover", "report", "research", "memory", "finish"]
FPS, W, H = 30, 1280, 720
LIMIT = 113.0  # seconds of app footage, which keeps the whole video under two minutes with its cards
PACE = 1.2  # raise slightly (up to about 1.2) if the session runs long
STILL = 1.6  # the longest nothing may happen on screen, in seconds
CLOSEST = 860  # never zoom in further than this many page pixels, to stay sharp

shutil.rmtree(PUBLIC, ignore_errors=True); (PUBLIC / "f").mkdir(parents=True)
frames, steps, cuts, copied = [], [], [], {}

def ease(k):
    return k * k * k * (k * (6 * k - 15) + 10)

def framed(box, pad):
    if not box: return (0.0, 0.0, float(W))
    x, y, w, h = box
    y, h = max(0, y), min(h, H - max(0, y))
    width = min(W, max(w + 2 * pad, (h + 2 * pad) * W / H, CLOSEST)); height = width * H / W
    return (min(max(0, x + w / 2 - width / 2), W - width), min(max(0, y + h / 2 - height / 2), H - height), width)

for stage in STAGES:
    folder = RAW / stage
    if not (folder / "events.json").exists():
        print("not filmed yet:", stage); continue
    events = json.loads((folder / "events.json").read_text())
    pictures = [e for e in events if e["kind"] == "frame"]
    begin, end = max(events[0]["t"], pictures[0]["t"]), events[-1]["t"]
    # Pieces of real time, each played at its own speed.
    pieces, at, squeeze = [], begin, None
    for e in events:
        if e["kind"] == "fast": pieces.append((at, e["t"], PACE)); at, squeeze = e["t"], e.get("seconds", 6.0)
        if e["kind"] == "normal" and squeeze:
            pieces.append((at, e["t"], max(PACE, (e["t"] - at) / squeeze))); at, squeeze = e["t"], None
    pieces.append((at, end, PACE))
    # Stretches where neither the page nor the cursor changes are only waiting, so they are shortened.
    alive = sorted(e["t"] for e in events if e["kind"] in ("frame", "cursor", "press", "step", "look", "server stopped")) + [end]
    tight = []
    for a, b, speed in pieces:
        marks = [a] + [t for t in alive if a < t < b] + [b]
        for x, y in zip(marks, marks[1:]):
            shown = (y - x) / speed
            tight.append((x, y, speed if shown <= STILL else (y - x) / STILL))
    pieces = tight
    clock = []  # real time shown by each video frame of this stage
    carry = 0.0
    for a, b, speed in pieces:
        t = a + carry * speed
        while t < b: clock.append(t); t += speed / FPS
        carry = (t - b) / speed
    first = len(frames); cuts.append(first)
    video_time = lambda t: first + bisect.bisect_left(clock, t)
    pt, cur = [e["t"] for e in pictures], [e for e in events if e["kind"] == "cursor"]
    ct, presses = [e["t"] for e in cur], [e["t"] for e in events if e["kind"] == "press"]
    looks = [(video_time(e["t"]), framed(e["box"], e["pad"])) for e in events if e["kind"] == "look"]
    for e in events:
        if e["kind"] == "step": steps.append({"from": max(first, video_time(e["t"])), "text": e["text"], "note": "Sped up" if "works out" in e["text"] else e["note"]})
    cam_from = cam_to = cam = (0.0, 0.0, float(W)); cam_at = -999
    for i, t in enumerate(clock):
        n = first + i
        while looks and looks[0][0] <= n:
            cam_from, cam_to, cam_at = cam, looks.pop(0)[1], n
        k = ease(min(1, (n - cam_at) / 30)); cam = tuple(a + (b - a) * k for a, b in zip(cam_from, cam_to))
        pic = pictures[max(0, bisect.bisect_right(pt, t) - 1)]["file"]
        if (stage, pic) not in copied:
            copied[stage, pic] = len(copied); shutil.copy(folder / pic, PUBLIC / "f" / f"{copied[stage, pic]}.jpg")
        j = max(0, bisect.bisect_right(ct, t) - 1); a, b = cur[j], cur[min(j + 1, len(cur) - 1)]
        s = 0 if b["t"] <= a["t"] or b["t"] - a["t"] > 0.1 else min(1, max(0, (t - a["t"]) / (b["t"] - a["t"])))
        pressed = next((round(t - p, 2) for p in reversed(presses) if 0 <= t - p < 0.6), None)
        frames.append([copied[stage, pic], round(a["x"] + (b["x"] - a["x"]) * s, 1), round(a["y"] + (b["y"] - a["y"]) * s, 1), *(round(v, 2) for v in cam), pressed])
    print(stage, "real", round(end - begin, 1), "s, shown", round(len(clock) / FPS, 1), "s")

(HERE / "src" / "edit.json").write_text(json.dumps({"frames": frames, "steps": steps, "cuts": cuts}))
seconds = len(frames) / FPS
if seconds > LIMIT: print(f"TOO LONG by {seconds - LIMIT:.1f} s: needs PACE {PACE * seconds / LIMIT:.2f} or less footage")
print("video", round(seconds, 1), "s,", len(copied), "pictures,", round(sum(f.stat().st_size for f in (PUBLIC / "f").iterdir()) / 1e6), "MB")
