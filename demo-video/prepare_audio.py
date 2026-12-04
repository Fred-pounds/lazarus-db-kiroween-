"""Prepares one clean WAV per script line in <build>/audio/.

For each line in script.json it uses your recording <voice_dir>/<id>.<wav|mp3|m4a|ogg|webm|flac> when present;
otherwise it falls back to text-to-speech (edge-tts, if installed) so the video can still be built.
Recordings are trimmed of leading/trailing silence, high-passed, de-noised, gently compressed and leveled."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
voice_dir = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else None
build = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "build"
out = build / "audio"
out.mkdir(parents=True, exist_ok=True)
script = json.loads((HERE / "script.json").read_text())
EXTS = ("wav", "mp3", "m4a", "ogg", "webm", "flac", "aac")
# Long pauses inside a take are shortened to 0.4 s; then de-noise, compress and level.
CLEAN = ("silenceremove=stop_periods=-1:stop_threshold=-40dB:stop_duration=0.55:stop_silence=0.4,"
         "highpass=f=80,afftdn=nf=-25,acompressor=threshold=-20dB:ratio=3:attack=10:release=200,"
         "loudnorm=I=-16:TP=-1.5:LRA=7")


def speech_bounds(src):
    """Start and end of the speech in a take, ignoring blips under 0.15 s (the key click that starts or
    stops a recording). Returns (start, end) in seconds with a small margin, or None if nothing is found."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(src), "-af", "silencedetect=n=-40dB:d=0.12", "-f",
                          "null", "-"], capture_output=True, text=True).stderr
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "csv=p=0", str(src)]))
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    # sound segments are the gaps between silences
    edges, cur = [], 0.0
    for a, b in zip(starts, ends + [dur] * (len(starts) - len(ends))):
        if a > cur:
            edges.append((cur, a))
        cur = b
    if cur < dur:
        edges.append((cur, dur))
    voiced = [(a, b) for a, b in edges if b - a >= 0.15]
    if not voiced:
        return None
    return max(0.0, voiced[0][0] - 0.15), min(dur, voiced[-1][1] + 0.25)


tts = shutil.which("edge-tts") or str(Path(sys.executable).parent / "edge-tts")

used = {"voice": [], "tts": []}
for line in script:
    sid = line["id"]
    src = next((voice_dir / f"{sid}.{e}" for e in EXTS if voice_dir and (voice_dir / f"{sid}.{e}").exists()), None)
    if src is None:
        src = build / "tts" / f"{sid}-{hashlib.sha1(line['text'].encode()).hexdigest()[:8]}.mp3"
        src.parent.mkdir(parents=True, exist_ok=True)
        if src.exists() and subprocess.run(["ffprobe", "-v", "error", str(src)], capture_output=True).returncode != 0:
            src.unlink()                     # truncated by an earlier dropped connection
        if not src.exists():
            for attempt in range(8):
                r = subprocess.run([tts, "--voice", "en-US-AndrewNeural", "--rate", "+4%", "--text", line["text"],
                                    "--write-media", str(src)], capture_output=True)
                if r.returncode == 0 and subprocess.run(["ffprobe", "-v", "error", str(src)],
                                                        capture_output=True).returncode == 0:
                    break
                src.unlink(missing_ok=True)
                time.sleep(2 + 2 * attempt)
            else:
                sys.exit(f"no recording for {sid} in {voice_dir} and text-to-speech failed")
        used["tts"].append(sid)
        filt = "loudnorm=I=-16:TP=-1.5:LRA=7"
    else:
        used["voice"].append(sid)
        b = speech_bounds(src)
        filt = (f"atrim={b[0]:.3f}:{b[1]:.3f},asetpts=PTS-STARTPTS," if b else "") + CLEAN
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-af", filt, "-ar", "48000", "-ac", "1",
                    str(out / f"{sid}.wav")], check=True)
def length(f):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                          "csv=p=0", str(f)]))


# The video is the narration plus ~8.5 s of scene padding and must stay under 2:58. If the recorded takes
# run long, speed them up together (pitch kept) by just enough, never more than 8%.
BUDGET = 168.0
total = sum(length(out / f"{l['id']}.wav") for l in script)
if used["voice"] and total > BUDGET:
    tts_total = sum(length(out / f"{s}.wav") for s in used["tts"])
    tempo = (total - tts_total) / (BUDGET - tts_total)
    if tempo > 1.08:
        sys.exit(f"narration is {total:.1f}s; even 8% faster it would not fit under {BUDGET:.0f}s. "
                 "Re-record the longest lines a little tighter.")
    for sid in used["voice"]:
        f = out / f"{sid}.wav"
        tmp = f.with_suffix(".tmp.wav")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(f), "-af", f"atempo={tempo:.4f}", str(tmp)],
                       check=True)
        tmp.replace(f)
    print(f"takes sped up x{tempo:.3f} to fit the 3-minute limit")
    total = sum(length(out / f"{l['id']}.wav") for l in script)
print(f"voice: {len(used['voice'])} lines, tts: {len(used['tts'])} lines {used['tts'] or ''}; narration {total:.1f}s")
