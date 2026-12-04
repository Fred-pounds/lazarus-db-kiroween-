# Lazarus DB

**Raise dead software. Prove it came back the same.**

Kiroween 2026 · Category: **Resurrection** · License: [MIT](LICENSE)

- **Demo video (YouTube):** https://youtu.be/cdqURU1mCIo
- **Functional application:** https://lazarus-db.onrender.com (public replay demo; the free instance may take about a minute to wake up)
- **Code:** https://github.com/Fred-pounds/lazarus-db-kiroween-

## The problem

Python 2 has been dead since 2020, but a lot of its code still runs real businesses, full of rules nobody wrote
down. The obvious fix is to let an AI rewrite it, and a rewrite can look perfect while quietly changing what the
software does. We gave Gemini (gemini-3.5-flash-lite) a small Python 2 + SQLite inventory app. It produced a
FastAPI + PostgreSQL port in minutes that compiled and looked right. Then we checked what it actually does:

- **Adding a product crashed on every call** (52 of 52 cases): the original saves the product and returns its id,
  the port raises `InvalidRequestError`.
- **The money-rounding rule changed:** `round_currency(12.465)` returns 12.46 in the original and 12.47 in the port.
- No error, no warning: **158 of 847 behaviours had changed.**

## What Lazarus DB does

Lazarus DB doesn't trust the rewrite. It runs the original app and the new one side by side on the same inputs,
shows exactly where they disagree, repairs what it safely can, and flags the rest for a human. A legacy
Python 2 + SQLite application goes through six stages:

1. **Static autopsy** (no AI, nothing executed): languages, dependencies, schema, entry points and vulnerabilities
   such as SQL injection and weak hashing, each with file and line.
2. **Software DNA:** business rules, state transitions and invariants recovered from the source, each citing the
   exact lines it came from.
3. **Spec reconstruction:** Kiro-compatible `requirements.md` (EARS), `design.md`, `tasks.md` and a traceability map,
   so the resurrected app can keep being developed in Kiro.
4. **Synthesis:** a FastAPI + PostgreSQL application with parameterized SQL, Pydantic schemas, an Alembic migration,
   Docker Compose and a SQLite-to-PostgreSQL data-migration script.
5. **Independent differential verification:** the original runs on pinned CPython 2.7 and the new code on
   CPython 3.11 + PostgreSQL, in locked-down containers, across hundreds of boundary, property-based and stateful
   cases. Results, exceptions and database state are compared deterministically. **No AI judges the result**; the
   original is the source of truth.
6. **Counterexample-driven repair:** each divergence is shrunk to the smallest input that still breaks it and saved
   as a regression test. An AI-proposed patch is accepted only if it is small and every saved test still passes
   against the sealed original.

The web UI streams every stage live, and the **"What the modern port changed"** panel sums up a run: which
operations changed, a real example call with the original and ported result, and whether each one was repaired or
still differs. The resurrection report and a ZIP export (new app, specs, migration, evidence) close the run.

**Result of the real run shown in the video:** 158 of 847 behaviours changed at first. A one-line fix
(`RETURNING id`) made `add_product` match every time and a second accepted fix repaired `get_order`, so 53 behaviours
were repaired and re-verified. Every rounding patch was rejected for changing too much, so `round_currency` and
`get_product` (105 cases) stay flagged for a human. Final: 743 of 849 agree, and the report says exactly where the
rest differ. A Controlled Demonstration with a seeded integer-division defect shows the loop fully closing: 252
divergent cases minimized to one call, fixed with a one-character patch (`/` to `//`), 0 divergences on a held-out
seed.

## Try it

### Public demo (no API key, nothing executed)

```bash
git clone https://github.com/Fred-pounds/lazarus-db-kiroween-.git
cd lazarus-db-kiroween-
docker compose up --build        # LAZARUS_DEMO_MODE=restricted is the default
```

Open http://localhost:8000, pick **Inventory & Orders** and start it. The demo replays two recorded runs: the real
LIVE run with gemini-3.5-flash-lite (every stage, including the AI-written application and its verification), and
the Controlled Demonstration - Seeded Defect. Requires Docker and Docker Compose v2.

### Live mode (real AI, real sandboxed verification)

```bash
export LAZARUS_AI_PROVIDER=gemini                  # or "openai"
export LAZARUS_AI_MODEL=gemini-3.5-flash-lite       # any JSON-mode model works
export LAZARUS_AI_API_KEY=your-key-here
make engine-images && make up-local
```

`make up-local` mounts the Docker socket so verification containers can run. That is equivalent to root on the host,
so use it only on your own machine.

## How we used Kiro

Lazarus DB was built spec-first in the **Kiro IDE**, and everything Kiro used is in [`.kiro/`](.kiro). We
deliberately kept to three Kiro features and used them deeply: specs to plan and implement, steering to hold the
non-negotiable rules, and an agent hook to enforce them on every save. We did not use custom agents, MCP servers or
Kiro powers; the verification engine's own sandbox and test suite gave the agent the feedback it needed.

### Spec-driven development

- [`requirements.md`](.kiro/specs/requirements.md): EARS requirements with stable `LDB-*` IDs.
- [`design.md`](.kiro/specs/design.md): data contracts, the six-stage pipeline, the sandbox, the UI, and eight
  correctness properties (archive safety, business-rule ID stability, baseline integrity, repair non-regression,
  classification determinism, traceability, no secret exposure, honest agreement reporting).
- [`tasks.md`](.kiro/specs/tasks.md): 11 milestones, each gated by an acceptance test. Every task maps to
  requirement IDs and records where the build deviated from the design and why, so the spec stayed true to the code.

The spec mattered most where correctness is subtle. "Same behaviour" had to be pinned down precisely (int vs float,
exception classes, database state after every step) before any code was written; vibe coding would have produced a
comparer that looked right and quietly disagreed with itself. Implementing milestone by milestone, each with its own
acceptance test, also kept a large system (pipeline, sandbox, verifier, repair loop, UI) shippable at every step.

### Steering docs

Five always-included documents hold the rules the agent may never break:
[`product.md`](.kiro/steering/product.md), [`structure.md`](.kiro/steering/structure.md),
[`tech.md`](.kiro/steering/tech.md), [`security.md`](.kiro/steering/security.md) and
[`verification.md`](.kiro/steering/verification.md). The strategy that made the biggest difference was writing
down what must never happen: every inferred business rule cites source evidence, no LLM judges equivalence, the
legacy baseline is sealed and never edited, and claims stay within the tested scope. Those rules are also why the
product reports 105 unrepaired cases honestly instead of showing a green checkmark.

### Agent hooks

The **Differential Guardian** ([`differential-guardian.json`](.kiro/hooks/differential-guardian.json),
[`differential-guardian.sh`](.kiro/hooks/differential-guardian.sh)) runs the fast unit and differential regression
suite every time the agent saves a Python file under `engine/`, and tells it to fix the implementation rather than
edit the legacy baseline, expected outputs, regression cases or existing tests. It turned "did that change break
verification?" from a manual step into an automatic check on every edit (376 tests pass at the time of the video).

### Property-based testing

The design's correctness properties became Hypothesis tests (for example, archive validation: no path traversal,
stable results). The verifier itself is property-based: it generates boundary and random inputs with Hypothesis
strategies and runs a stateful `RuleBasedStateMachine` over order workflows, so the two apps are compared on inputs
nobody wrote by hand. Boundary values such as half-cent amounts (`12.465`) are where the AI port's rounding change
shows up.

### Specs as output

Lazarus closes the loop: Stage 3 writes Kiro-compatible specs for the resurrected application and exports them under
its own `.kiro/specs/`, so the next team can continue in Kiro.

## Technical reference

### Development (without Docker)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export JOBS_ROOT=/tmp/lazarus-dev
export LAZARUS_AI_PROVIDER=gemini
export LAZARUS_AI_API_KEY=your-key-here

uvicorn lazarus.main:app --reload --port 8000
```

### Run tests

```bash
make test-m1
```

### Verification engine (Stages 5 and 6)

The engine runs the original legacy code on pinned CPython 2.7 and the modern
implementation on pinned CPython 3.11, each in a throw-away container with no
network, a non-root user, all capabilities dropped, 256 MB memory, 0.5 CPU,
64 processes, a read-only root and source, and a 10 s per-case timeout.
Results are compared deterministically (no LLM).

```bash
make verify-benchmark   # correct reference port: expect 0 unexpected divergences
make verify-demo        # Controlled Demonstration - Seeded Defect: detect, minimize, repair
make test-engine        # Docker-backed sandbox and end-to-end tests
```

What is verified: in a LIVE job, the AI-synthesized business core (`app/core/*`,
contract v1) is differentially verified against the legacy program on PostgreSQL.
The hand-written ports in `fixtures/modern/` are the benchmark and seeded-defect
targets.

After synthesis, the generated application itself is checked in the same sandbox
(`lazarus-modern-runtime:2`, built by `make engine-images`): every file compiles,
`app.main` imports, the Alembic migration builds exactly the columns and
constraints of `app/core/schema.sql` (twice, and reverses cleanly), and the
generated HTTP tests pass against PostgreSQL. Those tests call every route, fail
on any 5xx, and fail when a route returns a core number with a different numeric
type (for example `45.0` where the verified core returns `45`). Static checks
reject interpolated SQL, weak password hashing, and an Argon2id claim the code
does not implement. A failed check makes the job PARTIALLY_VERIFIED and is listed
in the report. The HTTP layer is checked for crashes and value fidelity, not
differentially verified route by route.

Hand-written inputs to the verifier (never edited by synthesis or repair):
`fixtures/differential/inventory-orders/cases.json` (known cases) and
`policy.json` (approved normalizations and intentional security changes).

Snap-packaged Docker cannot run containers with `no-new-privileges`. The
runner refuses to start on such hosts unless `LAZARUS_SANDBOX_ALLOW_NO_NNP=1`
is set, and then records the missing control in every verification report.

### Configuration

Copy `.env.example` to `.env` (gitignored) and fill in what you need. Real environment variables win.

| Variable | Meaning |
|---|---|
| `LAZARUS_AI_PROVIDER`, `LAZARUS_AI_API_KEY`, `LAZARUS_AI_MODEL` | Live (AI-assisted) mode. Without a key, only deterministic and replay modes are available. |
| `LAZARUS_AI_MAX_RPM` | Client-side requests-per-minute cap. Free tiers are small (one tested model allowed 5/minute and 20/day), and a full run makes about 20 calls. A quota error fails the job with the provider's explanation instead of retrying. |
| `LAZARUS_SANDBOX_ALLOW_NO_NNP` | Set `1` on hosts whose Docker cannot enforce `no-new-privileges` (for example snap Docker). Recorded in every verification report. |
| `LAZARUS_DEMO_MODE=restricted` | Public demo: replay only, no uploads, nothing executed. |

The default `docker compose up` is the safe public deployment: no Docker socket, no API key passed in.
`docker-compose.exec.yml` (`make up-local`) is the opt-in local mode with live verification. It mounts the
Docker socket, which is equivalent to root on the host, so never use it on a public server.

### Quality gates

| Command | What it checks |
|---|---|
| `make test-fast` | About 370 unit, API, property and security tests. No Docker. |
| `make test-engine`, `make test-appcheck`, `make test-e2e` | Sandbox controls, real PostgreSQL verification, data migration, the generated application checks, and the full LIVE pipeline with a scripted stand-in for the AI. |
| `make fixtures` | Static autopsy of every curated sample against its documented findings. |
| `cd frontend && npm run build` | Runs the WCAG contrast gate, type-checks, then builds. |
| `make a11y BASE=... JOBS="..."` | axe-core audit of every view at desktop and phone width. |
| `make clean-sandbox` | Removes verification containers left behind by a killed run. |

Security tests (`tests/test_security.py`) cover hostile archives including decompression bombs, prompt-wrapper
breakout, API keys and host paths in every endpoint, and interpolated SQL in generated code.
Logs are one JSON object per line with job, stage, event type and duration, with keys, host paths and long
user content removed.

### Data migration

Generated applications include `scripts/migrate_sqlite_to_postgres.py`. It refuses a non-empty target,
checks every value against the PostgreSQL column type (SQLite is loosely typed), runs in one transaction,
and advances identity sequences. `--dry-run` validates everything and rolls back.

### Bundled samples

| ID | Name | Description |
|----|------|-------------|
| `inventory-orders` | Inventory & Orders | Python 2 inventory management with SQL injection vulnerabilities (recorded LIVE replay) |
| `inventory-orders-defective` | Controlled Demonstration - Seeded Defect | Same legacy app against a port with a deliberately planted integer-division defect (recorded replay) |
| `legacy-auth` | Legacy Authentication | Insecure MD5 password hashing and session management |
| `order-reporting` | Order Reporting | Legacy SQL reporting with Python 2 integer division issues |

### Project structure

```
lazarus-db/
├── backend/          # FastAPI application
│   ├── lazarus/      # Main package
│   │   ├── ai/       # AI provider abstraction
│   │   ├── api/      # FastAPI routers
│   │   ├── engine/   # Sandboxed differential verification, minimization, repair
│   │   ├── models/   # Pydantic data contracts
│   │   ├── pipeline/ # Stage implementations
│   │   └── store/    # Job persistence
│   └── tests/        # pytest test suite
├── frontend/         # React + TypeScript + Vite UI
├── fixtures/         # Bundled legacy sample applications
├── replays/          # Recorded runs replayed by the public demo
├── .kiro/            # Kiro specs, steering and the Differential Guardian hook
└── docker-compose.yml
```

### Makefile targets

```bash
make dev          # Start backend in reload mode
make test         # Run all tests
make test-m1      # Run Milestone 1 tests
make fixtures     # Validate fixture applications
make demo         # Start in demo/replay mode
make export-replay # Re-record the deterministic replays
```

Record a finished job (for example a LIVE run) as a sample's replay:

```bash
cd backend && JOBS_ROOT=<jobs root> .venv/bin/python -m lazarus.pipeline.replay record --job-id <id> --sample inventory-orders
```
