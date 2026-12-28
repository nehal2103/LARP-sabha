"""Lists Western English voices and records the same lines with a shortlist, for choosing by ear."""
import asyncio, pathlib
import edge_tts
from mutagen.mp3 import MP3

SHORTLIST = ["en-US-AndrewNeural", "en-US-BrianNeural", "en-US-ChristopherNeural", "en-US-AvaNeural", "en-US-EmmaNeural", "en-GB-OliverNeural", "en-GB-HollieNeural"]
TEXT = ("Meet Paper Prep Tutor. Give it a paper and a deadline, and an AI agent prepares what you need to learn. "
        "It can also report on new papers from Open Alex and archive.")
OUT = pathlib.Path("voice-samples")

async def main():
    voices = {v["ShortName"]: v for v in await edge_tts.list_voices()}
    for n, v in voices.items():
        if v["Locale"] in ("en-US", "en-GB", "en-AU", "en-CA", "en-IE", "en-NZ"):
            print(n, v["Gender"], v["VoiceTag"].get("VoicePersonalities"))
    turn = asyncio.Semaphore(2)
    async def one(name):
        if name not in voices: return print("not offered:", name)
        for attempt in range(4):
            try:
                async with turn:
                    path = OUT / f"{name.split('-')[1]}-{name.split('-')[2].replace('Neural', '')}.mp3"
                    await edge_tts.Communicate(TEXT, name).save(str(path))
                return print("saved", path.name, round(MP3(path).info.length, 1))
            except edge_tts.exceptions.EdgeTTSException:
                await asyncio.sleep(3)
        print("failed:", name)
    await asyncio.gather(*map(one, SHORTLIST))

asyncio.run(main())
