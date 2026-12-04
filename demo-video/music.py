"""Composes the soft music bed for the demo (no samples, no downloads): a slow Am-F-C-G pad with a sub bass,
and a gentle bell arpeggio that enters when the solution does. Writes a 48 kHz stereo wav.
    python music.py <out.wav> <seconds> [arp_in_seconds]"""
import subprocess
import sys
import numpy as np

SR = 48000
out, T = sys.argv[1], float(sys.argv[2])
ARP_IN = float(sys.argv[3]) if len(sys.argv) > 3 else 45.0
BAR = 4.0  # one chord per bar, 60 bpm feel
hz = lambda m: 440.0 * 2 ** ((m - 69) / 12)
CHORDS = [[57, 60, 64, 69], [53, 57, 60, 65], [48, 55, 60, 64], [55, 59, 62, 67]]  # Am F C G
n = int(T * SR)
L, R = np.zeros(n), np.zeros(n)
rng = np.random.default_rng(7)


def env(length, a, r):
    e = np.ones(length)
    ai, ri = int(a * SR), int(r * SR)
    e[:ai] = np.linspace(0, 1, ai) ** 2
    e[-ri:] *= np.linspace(1, 0, ri) ** 1.5
    return e


def add(sig, start, pan=0.0):
    i = int(start * SR)
    j = min(n, i + len(sig))
    if j <= i:
        return
    L[i:j] += sig[: j - i] * (1 - pan) / 2 ** 0.5
    R[i:j] += sig[: j - i] * (1 + pan) / 2 ** 0.5


bars = int(np.ceil(T / BAR))
for b in range(bars):
    ch = CHORDS[b % 4] if b < bars - 2 else [57, 60, 64, 69]  # resolve on Am at the end
    t0, ln = b * BAR, BAR + 2.0  # overlap so chords crossfade
    t = np.arange(int(ln * SR)) / SR
    e = env(len(t), 1.6, 2.4)
    for k, m in enumerate(ch):
        f = hz(m)
        for det, pan in ((-0.12, -0.6), (0.12, 0.6)):
            ff = f * 2 ** (det / 12 * 0.08)
            s = np.sin(2 * np.pi * ff * t) + 0.25 * np.sin(2 * np.pi * 2 * ff * t) + 0.08 * np.sin(2 * np.pi * 3 * ff * t)
            s *= 1 + 0.15 * np.sin(2 * np.pi * (0.13 + 0.03 * k) * t + k)
            add(0.035 * s * e, t0, pan)
    root = hz(ch[0] - 12 if ch[0] >= 52 else ch[0])
    add(0.07 * np.sin(2 * np.pi * root / 2 * t) * e, t0)

# bell arpeggio: eighth notes at 0.5 s, chord tones up an octave, soft and decaying
step, k = 0.5, 0
pattern = [0, 2, 1, 3, 2, 1]
t = ARP_IN
while t < T - 3:
    b = int(t // BAR)
    ch = CHORDS[b % 4] if b < bars - 2 else [57, 60, 64, 69]
    m = ch[pattern[k % len(pattern)]] + 12
    d = np.arange(int(1.6 * SR)) / SR
    f = hz(m)
    s = (np.sin(2 * np.pi * f * d) + 0.3 * np.sin(2 * np.pi * 2.01 * f * d)) * np.exp(-d * 3.2)
    s[: int(0.004 * SR)] *= np.linspace(0, 1, int(0.004 * SR))
    ramp = min(1.0, (t - ARP_IN) / 8.0)  # fade the arp in over 8 s
    add(0.05 * ramp * (0.8 + 0.2 * rng.random()) * s, t, pan=0.5 * np.sin(k * 0.9))
    t += step
    k += 1

x = np.stack([L, R], 1)
fade = np.ones(n)
fade[: 3 * SR] = np.linspace(0, 1, 3 * SR)
fade[-4 * SR:] = np.linspace(1, 0, 4 * SR)
x *= fade[:, None]
x /= np.abs(x).max() * 1.12
raw = out + ".raw.wav"
import wave
with wave.open(raw, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
    w.writeframes((x * 32767).astype("<i2").tobytes())
# warm it up: low-pass, a little room
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", raw, "-af",
                "lowpass=f=3200,aecho=0.8:0.75:90|170|310:0.28|0.18|0.1,alimiter=limit=0.9", out], check=True)
print("music:", out)
