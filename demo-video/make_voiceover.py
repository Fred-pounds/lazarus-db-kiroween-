"""Writes VOICEOVER.md, the recording sheet, from script.json. Target lengths come from the reference
narration in build/audio/ when it exists (run prepare_audio.py first)."""
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
script = json.loads((HERE / "script.json").read_text())


def secs(sid):
    f = HERE / "build" / "audio" / f"{sid}.wav"
    if not f.exists():
        return None
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(f)]))


def bold(text, words):
    for w in sorted(words, key=len, reverse=True):
        text = re.sub(r"(?<![\w*])" + re.escape(w) + r"(?![\w*])", "**" + w + "**", text, count=1)
    return text


times = [secs(l["id"]) for l in script]
total = sum(t for t in times if t) if all(times) else None
out = ["# Voice-over script: Lazarus DB demo (under 3:00)", "",
       "Record **one file per line**, named exactly as shown (for example `s01_hook.m4a`; `.wav`, `.mp3`, `.ogg`, "
       "`.webm`, `.flac` and `.aac` also work), into one folder. Then rebuild the video around your voice:", "",
       "```bash", "demo-video/build.sh ~/voiceover", "```", "",
       "The build trims silence at both ends of each take, removes hum and background hiss, evens out the volume, "
       "and makes every scene exactly as long as your take, so you don't need to hit the timings. Any line you skip "
       "falls back to the text-to-speech voice. The build stops if the video would run over 2:58.", "",
       "## How to sound like a person, not a script", "",
       "- **Talk to one person.** Picture a friend who codes, sitting next to you, and explain it to them. "
       "Don't \"announce\" it.",
       "- **Read each line twice out loud before recording.** If a phrase feels stiff in your mouth, change the "
       "words. Your own phrasing beats this text. Keep the numbers and names the same, since the captions and "
       "screen show them.",
       "- **Smile on the hook and the outro.** It's audible.",
       "- **Let the numbers land.** Short pause before 743, 105, 252, and \"zero point zero\".",
       "- Quiet room, mic a hand's width away. A phone voice-memo app is fine.",
       "- Leave a second of silence before and after each take. Re-record a whole line rather than patching it.",
       "- **Bold** words are the ones to lean on.", ""]
if total:
    out += [f"Targets are from the reference voice (total {total:.0f} s). You have roughly 30 s of slack overall, "
            "so a relaxed, natural pace is fine.", ""]
out += ["## Lines", ""]
for i, (l, t) in enumerate(zip(script, times), 1):
    out += [f"### {i}. `{l['id']}`" + (f" (about {round(t)} s)" if t else ""), "",
            f"*On screen: {l['on_screen']}*", "", "> " + bold(l["text"], l.get("emphasis", [])), ""]
(HERE / "VOICEOVER.md").write_text("\n".join(out))
print("wrote VOICEOVER.md")
