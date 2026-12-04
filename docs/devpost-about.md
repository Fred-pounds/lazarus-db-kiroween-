## Inspiration

Python 2 has been dead since January 2020, but a lot of its code still runs real businesses: inventory, billing,
orders. Those apps are full of rules nobody wrote down, and their authors have often moved on.

The obvious fix today is to let an AI rewrite them. So we tried it. We gave Gemini a small Python 2 + SQLite
inventory app, and in minutes it produced a FastAPI + PostgreSQL port that compiled and looked great. Then we checked
what it actually *does*:

- **Adding a product crashed on every single call.** The original saves the product and returns its id; the port
  raises `InvalidRequestError`.
- **The money-rounding rule changed.** `round_currency(12.465)` returns `12.46` in the original and `12.47` in the port.
- In total, **158 of 847 behaviours had changed**, with no error and no warning.

A rewrite can look perfect and still quietly change the rules. That is the real risk, and it inspired Lazarus DB:
**don't trust the rewrite, prove it.**

## What it does

Lazarus DB takes a legacy Python 2 + SQLite app through six stages:

1. **Static autopsy** (no AI): schema, entry points and vulnerabilities such as SQL injection, down to the line.
2. **Software DNA**: business rules recovered from the code, each tied to the lines it came from.
3. **Kiro specs**: `requirements.md`, `design.md` and `tasks.md`, so the new app can keep being built in Kiro.
4. **Synthesis**: an AI-written FastAPI + PostgreSQL application, with migrations and a data-migration script.
5. **Differential verification**: the original runs on real Python 2.7 and the new app on Python 3 + PostgreSQL,
   side by side in sandboxes, on hundreds of generated inputs. **No AI judges the result**; the original is the
   source of truth.
6. **Repair**: every difference is shrunk to the smallest input that still breaks it and saved as a test. An AI fix
   is accepted only if every saved test still passes against the sealed original.

In the real run, a one-line fix (`RETURNING id`) made `add_product` match every time, and 53 behaviours were repaired
and re-verified. Every rounding patch was rejected because it changed too much, so those cases stay flagged for a
human. The final agreement is

$$\frac{743}{849} \approx 87.5\%,$$

and the report says exactly where the remaining 105 cases differ. No fake green checkmarks.

## How we built it

We built Lazarus DB spec-first in the **Kiro IDE**.

- **Specs:** `requirements.md` (EARS requirements with stable `LDB-*` IDs), `design.md` (contracts, sandbox, UI and
  eight correctness properties) and `tasks.md` (11 milestones, each gated by an acceptance test). Every task records
  where the build deviated from the design and why, so the spec stayed true to the code.
- **Steering:** five always-on documents hold the rules the agent may never break: every business rule needs source
  evidence, no LLM judges equivalence, the legacy baseline is sealed, and no claim goes beyond what was tested.
- **Agent hook:** the *Differential Guardian* runs the unit and differential regression suite every time engine code
  is saved, and tells the agent to fix the implementation instead of editing baselines or tests.
- **Property-based testing:** Hypothesis generates boundary, random and stateful inputs, so the two apps are compared
  on inputs nobody wrote by hand.

Stack: FastAPI, Pydantic v2, SQLAlchemy 2, Hypothesis, Docker, PostgreSQL 15, React + TypeScript + Vite + Tailwind.
The AI side runs on Gemini (gemini-3.5-flash-lite), and OpenAI is supported too.

## Challenges we ran into

- **Defining "same behaviour" precisely.** `45` and `45.0` are not the same answer, exception classes matter, and the
  database state after every step has to match. Getting this strict but fair took several iterations.
- **Running untrusted legacy code safely.** Every case runs in a throw-away container with no network, a non-root
  user, all capabilities dropped, a read-only root filesystem, and memory, CPU and time limits.
- **Keeping the AI honest.** A real run showed the AI-written async layer was dead code. We made the application
  shell deterministic and kept the AI to the business core, which is the part we can verify.
- **Repair without cheating.** It is easy for a repair loop to "fix" a difference by breaking something else. Fixes
  are bounded in size and must pass every saved regression test against the sealed original, so some differences are
  honestly left unrepaired.

## What we learned

- "It compiles and looks right" is not evidence. Behaviour has to be measured against the original, not judged by a
  model.
- Writing down what must **never** happen (in steering) shaped the agent's output more than describing what should
  happen.
- Spec-first development made a large system (pipeline, sandbox, verifier, repair loop, UI) shippable milestone by
  milestone, with a test proving each step.
- Being honest about what is *not* fixed is a feature. A tool that flags 105 cases for a human is more trustworthy
  than one that shows a green checkmark.

## What's next

More legacy stacks (PHP 5, classic ASP), route-by-route verification of the HTTP layer, and an approval workflow for
behaviour changes that are intentional.
