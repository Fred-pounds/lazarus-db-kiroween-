# Voice-over script: Lazarus DB demo (under 3:00)

Record **one file per line**, named exactly as shown (for example `s01_hook.m4a`; `.wav`, `.mp3`, `.ogg`, `.webm`, `.flac` and `.aac` also work), into one folder. Then rebuild the video around your voice:

```bash
demo-video/build.sh ~/voiceover
```

The build trims silence at both ends of each take, removes hum and background hiss, evens out the volume, and makes every scene exactly as long as your take, so you don't need to hit the timings. Any line you skip falls back to the text-to-speech voice. The build stops if the video would run over 2:58.

## How to sound like a person, not a script

- **Talk to one person.** Picture a friend who codes, sitting next to you, and explain it to them. Don't "announce" it.
- **Read each line twice out loud before recording.** If a phrase feels stiff in your mouth, change the words. Your own phrasing beats this text. Keep the numbers and names the same, since the captions and screen show them.
- **Smile on the hook and the outro.** It's audible.
- **Let the numbers land.** Short pause before 743, 105, 252, and "zero point zero".
- Quiet room, mic a hand's width away. A phone voice-memo app is fine.
- Leave a second of silence before and after each take. Re-record a whole line rather than patching it.
- **Bold** words are the ones to lean on.

Targets are from the reference voice (total 138 s). You have roughly 30 s of slack overall, so a relaxed, natural pace is fine.

## Lines

### 1. `s01_hook` (about 15 s)

*On screen: Card: terminal line, tombstone 'R.I.P. Python 2', then the Lazarus DB title*

> **Here's the problem**. Python 2 has been dead since 2020, but a lot of its code **still runs real businesses**, full of rules nobody wrote down. The obvious fix is to **let AI rewrite it**. But a rewrite can look perfect and still **quietly change what the software does**.

### 2. `s02_problem` (about 19 s)

*On screen: Card: the real Gemini port. Compiles and looks right, then the add_product crash and the rounding change appear*

> Here's a **real example**. We gave Gemini this inventory app, and it rewrote it for FastAPI and Postgres in minutes. It compiled. It **looked great**. Then we checked what it **actually does**. Adding a product crashes, **every single time**. And the money-rounding rule changed: twelve forty-six and a half now **rounds up, not down**.

### 3. `s03_solution` (about 12 s)

*On screen: Card: 'Don't trust the rewrite. Prove it.' Old app and new app run side by side on the same inputs*

> A cent sounds small. But **nothing in the code warns you**, and that's the **real risk**. Lazarus DB **doesn't trust the rewrite**. It runs the old app and the new one side by side, and shows you **exactly where they disagree**.

### 4. `s04_pipeline` (about 10 s)

*On screen: 'Example workflow' label, start the run, pipeline streams, zoom on the two SQL injection findings*

> Let's walk through how it works, **using that same app as the example**. First, it reads the old code with **no AI at all**, and flags **two SQL injections**, down to the line.

### 5. `s05_rules` (about 8 s)

*On screen: Software DNA: a business rule and its source evidence, then the Kiro tasks.md*

> Then it recovers the **business rules**, each tied to **the code it came from**, and writes them up as **Kiro specs**, so the new app is ready to keep building in Kiro.

### 6. `s06_verify` (about 16 s)

*On screen: Verification: 'What the modern port changed' panel. 158 changed, then the table of real examples*

> Now **the proof**. Both apps run in sandboxes, the original on **real Python 2.7**, across 847 generated scenarios. **No AI judges the result**. Gemini's port changed **158** behaviours, and here's a real example of each.

### 7. `s07_cex` (about 9 s)

*On screen: Counterexample: the minimized add_product crash, InvalidRequestError*

> Every difference is shrunk to the **smallest input** that still breaks it, and **saved as a test**. Here's that crash: the original saves the product, **the new app throws**.

### 8. `s08_repair` (about 14 s)

*On screen: Repair History: the accepted one-line fix, RETURNING id*

> Then Lazarus **repairs it**. The AI proposes a fix, and it's **only accepted** if the crash is gone and every saved test still passes against the **sealed original**. Here, **one line**: return the new ID. Add product **now matches**, every time.

### 9. `s09_review` (about 9 s)

*On screen: The rows still flagged: rounding and product lookups, 'still differs'*

> And when a fix isn't safe, **it says so**. Every rounding patch was rejected, so that change stays **flagged for a human** to decide. **No fake green checkmarks**.

### 10. `s10_kiro` (about 15 s)

*On screen: The real .kiro folder: tasks.md, verification steering, the hook and its live PASS*

> We built Lazarus the same way, **spec-first in Kiro**. Eleven milestones, each gated by a test. Steering **keeps the agent honest**: no rule without evidence, no claim beyond what was tested. And a hook re-runs the regression suite **every time engine code is saved**.

### 11. `s11_outro` (about 9 s)

*On screen: Resurrection Report downloads, then the closing title*

> You get the new app, its Kiro specs, a data migration, and the **evidence for every claim**. Lazarus DB. **Bring it back**, and **prove it's alive**.
