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

Targets are from the reference voice (total 168 s). You have roughly 30 s of slack overall, so a relaxed, natural pace is fine.

## Lines

### 1. `s01_hook` (about 18 s)

*On screen: Card: terminal line, tombstone 'R.I.P. Python 2', then the Lazarus DB title*

> Python 2 has been **dead since 2020**. But businesses **still depend on it**, and buried inside those old apps are years of rules **nobody bothered to write down**. With AI, rewriting that code seems easy. But **how do we know** the new app still does what the old one did?

### 2. `s02_problem` (about 23 s)

*On screen: Card: the real Gemini port. Compiles and looks right, then the add_product crash and the rounding change appear*

> So we tried it. We gave Gemini an old inventory app and asked it to modernize it with FastAPI and PostgreSQL. Within minutes, it **compiled and looked great**. But when we **actually tested it**, adding a product **crashed every single time**. Even the way it **rounded money** had changed, and **nothing warned us**.

### 3. `s03_solution` (about 15 s)

*On screen: Card: 'Don't trust the rewrite. Prove it.' Old app and new app run side by side on the same inputs*

> A **one-cent** difference might not sound like much. But imagine it across **thousands of transactions**. That's why we built **Lazarus DB**. Instead of trusting the rewrite, we run both apps **side by side** and find exactly where they disagree.

### 4. `s04_pipeline` (about 13 s)

*On screen: 'Example workflow' label, start the run, pipeline streams, zoom on the two SQL injection findings*

> Let me show you how it works, with that same app. First, Lazarus examines the old code **without any AI**, and it's already found **two SQL injections**, showing exactly where they are.

### 5. `s05_rules` (about 11 s)

*On screen: Software DNA: a business rule and its source evidence, then the Kiro tasks.md*

> Next, it pulls out the **business rules** hidden in the code, shows **where each one came from**, and turns them into **Kiro specs**, so developers can keep building on the new app.

### 6. `s06_verify` (about 19 s)

*On screen: Verification: 'What the modern port changed' panel. 158 changed, then the table of real examples*

> Now, this is **my favourite part**. Both apps run in isolated sandboxes, the original on **real Python 2.7**. Out of 847 generated scenarios, Gemini's rewrite behaved differently in **158**. And **no AI made that call**. We compare what both apps actually do.

### 7. `s07_cex` (about 11 s)

*On screen: Counterexample: the minimized add_product crash, InvalidRequestError*

> But we don't just tell you something's broken. Lazarus shrinks each problem to the **smallest input** that reproduces it, and **saves it as a test**. Here, the old app saves the product, and the new one **crashes**.

### 8. `s08_repair` (about 17 s)

*On screen: Repair History: the accepted one-line fix, RETURNING id*

> Can we fix that automatically? The AI proposes a repair, and we **only accept it** if nothing we've already verified breaks. Here, it took **one line**: RETURNING id. Now adding a product matches the original, **every time**.

### 9. `s09_review` (about 12 s)

*On screen: The rows still flagged: rounding and product lookups, 'still differs'*

> Of course, not everything can be fixed safely. Every rounding patch was **too risky**, so Lazarus **rejected** them. Instead of pretending it all works, it **flags those differences** for a developer to review.

### 10. `s10_kiro` (about 18 s)

*On screen: The real .kiro folder: tasks.md, verification steering, the hook and its live PASS*

> We built Lazarus itself the same way, **in Kiro**. **Eleven milestones**, each backed by tests. **Steering** set rules the AI couldn't break, and an **agent hook**, Differential Guardian, reruns our regression tests whenever engine code changes.

### 11. `s11_outro` (about 10 s)

*On screen: Resurrection Report downloads, then the closing title*

> At the end, you get a modern app, its Kiro specs, a data migration script, and **evidence** of what actually works. Bringing old software back to life is **one thing**. **Proving it's alive** is another. This is **Lazarus DB**.
