"""Records one clip per scene from BRIEF.md, with word timings and measured lengths. Run from demo-video."""
import asyncio, json, pathlib, re
import edge_tts
from mutagen.mp3 import MP3

VOICE = "en-US-EmmaNeural"
RATE = "-14%"  # her normal pace leaves too little time to read the screens
SPOKEN = {"OpenAlex": "Open Alex", "arXiv": "archive"}  # said this way, captioned as written
TURN = asyncio.Semaphore(2)  # the service refuses many requests at once
OUT = pathlib.Path("public/voice")

scenes = {}
for line in pathlib.Path("BRIEF.md").read_text(encoding="utf-8").splitlines():
    m = re.match(r"\| (\d) (\w+) \| \d+s \|", line)
    if m:
        scenes[f"{m[1]}-{m[2]}"] = line.split("|")[4].strip()

async def record(name, text):
    spoken = text
    for written, said in SPOKEN.items():
        spoken = spoken.replace(written, said)
    for attempt in range(4):
        words, audio = [], b""
        try:
            async with TURN:
                async for part in edge_tts.Communicate(spoken, VOICE, rate=RATE, boundary="WordBoundary").stream():
                    if part["type"] == "audio":
                        audio += part["data"]
                    elif part["type"] == "WordBoundary":
                        words.append({"text": part["text"], "start": part["offset"] / 1e7, "end": (part["offset"] + part["duration"]) / 1e7})
            break
        except edge_tts.exceptions.EdgeTTSException:
            if attempt == 3:
                raise
            await asyncio.sleep(3)
    path = OUT / f"{name}.mp3"
    path.write_bytes(audio)
    # Give the script's own words, punctuation included, the times of the words that were spoken.
    captions, i = [], 0
    for token in text.split():
        said = token
        for written, s in SPOKEN.items():
            said = said.replace(written, s)
        want, got, start = re.sub(r"\W", "", said).lower(), "", None
        while got != want:
            w = words[i]; i += 1
            start = w["start"] if start is None else start
            got += re.sub(r"\W", "", w["text"]).lower()
            assert want.startswith(got), (name, token, w)
            end = w["end"]
        captions.append({"text": token, "start": round(start, 3), "end": round(end, 3)})
    assert i == len(words), name
    return name, {"text": text, "duration": round(MP3(path).info.length, 3), "words": captions}

async def main():
    done = dict(await asyncio.gather(*(record(n, t) for n, t in scenes.items())))
    (OUT / "timings.json").write_text(json.dumps(done, indent=1, ensure_ascii=False), encoding="utf-8")
    for n, d in done.items():
        print(n, d["duration"], len(d["words"]))
    print("total", round(sum(d["duration"] for d in done.values()), 1))

asyncio.run(main())
