"""Joins the recorded scenes with their narration, burns in captions, adds a faint drone, and checks the
result is under the Kiroween 3-minute limit.   python3 assemble.py <out.mp4> [build_dir]"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]).resolve()
B = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "build"
LIMIT = 178.0
script = json.loads((HERE / "script.json").read_text())
dur = lambda f: float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)]))
run = lambda *a: subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *map(str, a)], check=True)

run("-i", B / "clips/s12a.mp4", "-i", B / "clips/s12b.mp4", "-filter_complex", "[0][1]concat=n=2:v=1:a=0",
    "-c:v", "libx264", "-crf", "18", B / f"clips/{script[-1]['id']}.mp4")  # the outro is report + closing card
fmt = lambda s: "%02d:%02d:%02d,%03d" % (s // 3600, s % 3600 // 60, int(s % 60), int(round((s - int(s)) * 1000)) % 1000)
parts, srt, t, n, lead = [], [], 0.0, 1, 0.25
for line in script:
    sid, text = line["id"], line["text"]
    v, a, av = B / f"clips/{sid}.mp4", B / f"audio/{sid}.wav", B / f"clips/{sid}_av.mp4"
    vd, ad = dur(v), dur(a)
    run("-i", v, "-i", a, "-filter_complex",
        f"[0:v]fade=t=in:st=0:d=0.3,fade=t=out:st={vd - 0.3:.3f}:d=0.3[v];[1:a]adelay=250|250,apad[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{vd:.3f}", "-c:v", "libx264", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", av)
    parts.append(av)
    sents = [s.strip() for s in re.split(r"(?<=[.:?!])\s+", text) if s.strip()]
    tot, st = sum(len(s) for s in sents), t + lead
    for s in sents:
        d = ad * len(s) / tot
        if len(s) > 60:
            words, half, acc, l1 = s.split(), len(s) // 2, 0, []
            for w in words:
                if acc + len(w) > half and l1:
                    break
                l1.append(w); acc += len(w) + 1
            s = " ".join(l1) + "\n" + " ".join(words[len(l1):])
        srt.append(f"{n}\n{fmt(st)} --> {fmt(st + d - 0.05)}\n{s}\n"); n += 1; st += d
    t += vd
(B / "captions.srt").write_text("\n".join(srt))
(B / "parts.txt").write_text("".join(f"file '{p}'\n" for p in parts))
run("-f", "concat", "-safe", "0", "-i", B / "parts.txt", "-c", "copy", B / "joined.mp4")
T = dur(B / "joined.mp4")
if T > LIMIT:
    sys.exit(f"video is {T:.1f}s, over the {LIMIT:.0f}s budget: speak a little faster or trim lines in script.json")
# Soft music bed under the voice (composed by music.py, no samples); the arpeggio enters with the solution
# (third line), and the bed ducks under the voice with a sidechain compressor.
arp_in = sum(dur(B / f"clips/{l['id']}.mp4") for l in script[:2])
subprocess.run([os.environ.get("TTS_PYTHON", sys.executable), str(HERE / "music.py"), str(B / "music.wav"), f"{T + 1:.2f}", f"{arp_in:.2f}"], check=True)
style = ("FontName=DejaVu Sans,FontSize=12,PrimaryColour=&H00FFFFFF,BackColour=&H33000000,OutlineColour=&H33000000,"
         "BorderStyle=3,Outline=6,Shadow=0,MarginV=16")
run("-i", B / "joined.mp4", "-i", B / "music.wav", "-filter_complex",
    f"[0:a]asplit=2[vo][key];[1:a]atrim=0:{T:.3f},volume=0.30[mus];"
    f"[mus][key]sidechaincompress=threshold=0.02:ratio=5:attack=40:release=600:makeup=1[bed];"
    f"[vo][bed]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-15:TP=-1.5:LRA=11[a];"
    f"[0:v]subtitles={B / 'captions.srt'}:force_style='{style}'[v]",
    "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-preset", "slow", "-pix_fmt", "yuv420p",
    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", OUT)
(OUT.with_suffix(".srt")).write_text((B / "captions.srt").read_text())
print(f"done: {OUT} ({dur(OUT):.1f}s), captions: {OUT.with_suffix('.srt')}")
