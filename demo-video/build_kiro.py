"""Builds build/kiro.html: an editor-style view of the project's real .kiro files and a real run of the
Differential Guardian hook. Nothing is invented: every line shown is read from the repository or from
the hook's output at build time."""
import html
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1])
TEMPLATE = Path(__file__).with_name("kiro_template.html")


def excerpt(path: Path, start_marker: str, n: int, width: int = 92):
    lines = path.read_text(encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lines) if start_marker in l)
    out = []
    for k, l in enumerate(lines[i:i + n], start=i + 1):
        out.append((k, l if len(l) <= width else l[: width - 1] + "…"))
    return out


def render(lines, marks):
    rows = []
    for no, text in lines:
        hot = any(m in text for m in marks)
        rows.append('<div class="ln%s"><span class="no">%d</span><span class="tx">%s</span></div>'
                    % (" hot" if hot else "", no, html.escape(text) or "&nbsp;"))
    return "\n".join(rows)


def hook_output():
    r = subprocess.run(["bash", str(ROOT / ".kiro/hooks/differential-guardian.sh")], capture_output=True, text=True,
                       timeout=120)
    tail = [l for l in r.stdout.splitlines() if l.strip()][-2:]
    return [l for l in tail if "warnings" in l or "GUARDIAN" in l]


tasks = excerpt(ROOT / ".kiro/specs/tasks.md", "## Milestone 8", 16)
steer = excerpt(ROOT / ".kiro/steering/verification.md", "# Independent Behavioral Verification Protocol", 20)
hook = [(k + 1, l) for k, l in enumerate((ROOT / ".kiro/hooks/differential-guardian.json").read_text().splitlines())]
out_lines = hook_output()
if not any("PASS" in l for l in out_lines):
    sys.exit("Differential Guardian did not pass; refusing to show it in the video:\n" + "\n".join(out_lines))

page = TEMPLATE.read_text(encoding="utf-8")
page = page.replace("{{TASKS}}", render(tasks, ["- [x]", "Acceptance test"]))
page = page.replace("{{STEER}}", render(steer, ["Do not let the synthesis or repair agent alter the baseline",
                                                "not universal mathematical proof"]))
page = page.replace("{{HOOK}}", render(hook, ['"trigger"', '"matcher"', '"command"']))
page = page.replace("{{HOOKOUT}}", json.dumps(out_lines))
OUT.write_text(page, encoding="utf-8")
print("kiro scene:", OUT, out_lines)
