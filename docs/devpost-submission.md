# Lazarus DB: Devpost submission draft

**Category:** Resurrection
**Tagline:** Raise dead software. Prove it came back the same.

## Inspiration
Python 2 has been dead since 2020, but a lot of its code still runs real businesses, full of rules nobody wrote down.
The obvious fix is to let an AI rewrite it. We tried: Gemini ported a small inventory app to FastAPI + PostgreSQL in
minutes. It compiled and looked great. Then we checked what it actually does: **adding a product crashed on every call,
and the money-rounding rule changed** (`round_currency(12.465)` gave 12.46 before and 12.47 after). No error, no
warning: **158 of 847 behaviours had quietly changed.** A rewrite can look perfect and still change what the software
does. Modernization is a knowledge-recovery and verification problem, not a code-generation one.

## What it does
Lazarus DB doesn't trust the rewrite: it runs the old app and the new one side by side on the same inputs and shows
exactly where they disagree. A Python 2 + SQLite application goes through six stages:
1. **Static autopsy** (no AI): languages, schema, entry points, SQL injection, weak hashing, with file and line.
2. **Software DNA**: business rules recovered from the source, each citing the exact lines it came from.
3. **Spec reconstruction**: Kiro-compatible `requirements.md` (EARS), `design.md`, `tasks.md` and a traceability map.
4. **Synthesis**: a FastAPI + PostgreSQL application with parameterized SQL, an Alembic migration, Docker Compose and a data-migration script.
5. **Independent differential verification**: the original runs on pinned CPython 2.7 and the new code on CPython 3.11 + PostgreSQL, in locked-down containers, across hundreds of boundary, property-based and stateful cases. Comparison is deterministic and type-strict; **no AI judges the result** and the original is the source of truth.
6. **Counterexample-driven repair**: each divergence is shrunk to the smallest input that still breaks it and saved as a regression test. AI-proposed fixes are accepted only if every saved test still passes against the sealed original, and small, bounded patches only.

The **"What the modern port changed"** panel puts it in one view: which operations changed, a real example call with
the original and ported result, and whether each was repaired or still differs.

**The real run in the video** (gemini-3.5-flash-lite, recorded and replayable in the public demo):
- Initial verification: 158 of 847 behaviours changed (cases that differed: add_product 52 of 52, get_product 95 of 104, round_currency 10 of 108, get_order 1 of 50).
- Repair: a one-line fix (`RETURNING id`) made add_product match every time, and a second accepted fix repaired get_order. 53 behaviours repaired and re-verified.
- Honest results: every rounding patch was rejected because it changed too much, so round_currency and get_product (105 cases) stay flagged for a human to decide. Final: 743 of 849 agree, and the report says exactly where the rest differ. No fake green checkmarks.

The Controlled Demonstration (a seeded integer-division defect) shows the full loop closing: 252 divergent cases
minimized to one call, repaired with a one-character patch (`/` to `//`), and 0 divergences on a held-out seed.

## How we built it (with Kiro)
- **Kiro IDE**, using specs, steering and hooks (no custom agents, MCP or powers).
- **Specs:** `.kiro/specs/requirements.md`, `design.md` and `tasks.md` (11 milestones, each gated by an acceptance test; every task maps to requirement IDs and records where the build deviated from the design and why).
- **Steering:** five always-included documents (product, structure, tech, security, verification) that fix the rules the agent may never break: evidence for every inferred rule, deterministic verification, a sealed baseline, and no claims beyond the tested scope.
- **Hooks:** the Differential Guardian runs the unit and differential regression suite on every save under `engine/`, and tells the agent to fix the implementation rather than edit baselines or tests.
- **Specs as output:** each resurrected app ships its own `.kiro/specs/`, so the next team can continue in Kiro.

Stack: FastAPI, Pydantic v2, SQLAlchemy 2, Hypothesis, Docker, PostgreSQL 15, React + TypeScript + Vite + Tailwind, Monaco.

## Challenges
- Making "same behaviour" precise: int vs float, exception classes, database state after every step.
- Running untrusted legacy code safely: no network, non-root, all capabilities dropped, read-only root, resource and time limits.
- Keeping the AI honest: a real run showed the AI-written async layer was dead code, so the application shell became deterministic and only the business core is model-written and verified.

## What's next
More legacy stacks (PHP 5, classic ASP), route-level differential verification of the HTTP layer, and an approval workflow for intentional behaviour changes.

## Try it
App: https://lazarus-db.onrender.com · Video: https://youtu.be/cdqURU1mCIo · Code: https://github.com/Fred-pounds/lazarus-db-kiroween- (MIT)

Social Blitz post (#KiroweenHackathon26): https://www.linkedin.com/posts/fredrick-andoh_kiroweenhackathon26-kiro-specdrivendevelopment-share-7534656637312245760-G6dE/

`docker compose up --build`, then open http://localhost:8000: the safe public demo replays the recorded LIVE run and the seeded-defect run. `make up-local` runs everything for real.
