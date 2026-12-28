"""Composes the background music from scratch: an original, calm loop. Run from demo-video, then see README.md."""
import wave
import numpy as np

RATE, BEAT = 44100, 60 / 76
BAR = 4 * BEAT
rng = np.random.default_rng(9)
note = lambda n: 440 * 2 ** ((n - 69) / 12)  # MIDI number to pitch

# Eight bars in D major: (bass, held chord, notes the melody picks from)
BARS = [
    (38, [57, 61, 64, 66], [69, 73, 76, 78]), (35, [57, 61, 62, 66], [69, 74, 78, 73]),
    (43, [57, 59, 62, 66], [71, 74, 78, 69]), (45, [57, 59, 62, 64], [69, 71, 76, 74]),
    (38, [57, 61, 64, 66], [73, 76, 81, 78]), (42, [57, 61, 64, 69], [73, 76, 69, 78]),
    (43, [55, 59, 62, 66], [74, 78, 71, 69]), (45, [57, 61, 62, 64], [73, 69, 74, 76]),
]
MELODY = [(0, 0), (1.5, 1), (2.5, 2)], [(0.5, 3), (2, 0)], [(0, 1), (1, 2), (3, 3)], [(0.5, 0), (2.5, 2)]

length = int(len(BARS) * BAR * RATE)
mix = np.zeros((length, 2))

def add(sound, at, gain, pan=0.0):
    """Mix a sound in, wrapping past the end to the start so the loop has no seam."""
    where = (int(at * RATE) + np.arange(len(sound))) % length
    np.add.at(mix[:, 0], where, sound * gain * np.cos((pan + 1) * np.pi / 4))
    np.add.at(mix[:, 1], where, sound * gain * np.sin((pan + 1) * np.pi / 4))

def pad(freq, seconds):
    t = np.arange(int(seconds * RATE)) / RATE
    tone = sum(np.sin(2 * np.pi * freq * d * t + rng.uniform(0, 6.28)) + 0.18 * np.sin(4 * np.pi * freq * d * t) for d in (0.9985, 1, 1.0015))
    swell = np.clip(t / 1.6, 0, 1) * np.clip((seconds - t) / 1.8, 0, 1)
    return tone / 3 * np.sin(swell * np.pi / 2) ** 2

def key(freq):
    """A soft, felt-piano-like tap."""
    t = np.arange(int(3.2 * RATE)) / RATE
    tone = sum(a * np.sin(2 * np.pi * freq * k * t) * np.exp(-t * (1.5 + 1.3 * k)) for k, a in ((1, 1), (2, 0.28), (3, 0.09)))
    return tone * np.clip(t / 0.012, 0, 1) * np.clip((3.2 - t) / 0.4, 0, 1)

for i, (bass, chord, tune) in enumerate(BARS):
    at = i * BAR
    add(pad(note(bass), BAR + 1.6), at, 0.30)
    for j, n in enumerate(chord):
        add(pad(note(n), BAR + 1.6), at, 0.13, pan=(j - 1.5) * 0.4)
    for beat, pick in MELODY[i % 4]:
        add(key(note(tune[pick])), at + beat * BEAT, 0.20, pan=0.25 if pick % 2 else -0.25)

# A gentle room, applied around the loop so its tail also wraps.
n = int(1.8 * RATE)
for side in (0, 1):
    room = rng.standard_normal(n) * np.exp(-np.arange(n) / RATE * 3.4)
    room = np.convolve(room, np.ones(14) / 14, "same")
    room /= np.sqrt((room**2).sum())
    wet = np.fft.irfft(np.fft.rfft(mix[:, side]) * np.fft.rfft(room, length), length)
    mix[:, side] += 0.35 * wet

mix *= 0.5 / np.abs(mix).max()
mix = np.tile(mix, (5, 1))  # over two minutes, so the video never reaches the end of the file
with wave.open("music/loop.wav", "wb") as f:
    f.setnchannels(2); f.setsampwidth(2); f.setframerate(RATE)
    f.writeframes((mix * 32767).astype("<i2").tobytes())
db = lambda x: 20 * np.log10(np.sqrt((x**2).mean()))
print("seconds", round(length / RATE, 2), "level dB", round(db(mix), 1), "seam step", np.abs(mix[0] - mix[-1]).max().round(4), "typical step", np.abs(np.diff(mix, axis=0)).mean().round(4))
