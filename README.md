# Lazarus DB

**Lazarus DB** is an autonomous software resurrection engine. It recovers undocumented business knowledge from obsolete Python 2 + SQLite applications and transforms them into modern, secure, maintainable FastAPI + PostgreSQL applications — with independently measured behavioral preservation.

## What it does

1. **Static Autopsy** — scans legacy source for language versions, dependencies, database schema, entry points, and security vulnerabilities.
2. **DNA Extraction** — recovers business rules, state transitions, and invariants grounded in source evidence.
3. **Spec Reconstruction** — produces `requirements.md`, `design.md`, `tasks.md`, and a traceability map compatible with Kiro's spec-driven workflow.
4. **Synthesis** — generates typed FastAPI endpoints, Pydantic schemas, SQLAlchemy models, Alembic migrations, and a Docker Compose deployment.
5. **Verification** — runs differential and property-based tests comparing legacy and modern implementations across hundreds of generated inputs.
6. **Repair** — autonomously patches unexpected behavioral divergences and re-runs the regression suite.

## Quickstart

### Prerequisites

- Docker and Docker Compose v2
- An API key for Gemini or OpenAI

### Run with Docker Compose

```bash
# Clone the repo
git clone <repo-url>
cd lazarus-db

# Configure your AI provider (edit or export)
export LAZARUS_AI_PROVIDER=gemini        # or "openai"
export LAZARUS_AI_MODEL=gemini-3.5-flash-lite   # the default; any JSON-mode model works
export LAZARUS_AI_API_KEY=your-key-here

# Start everything
docker compose up --build

# The API is now available at http://localhost:8000
# Health check: curl http://localhost:8000/health
```

### Run the public demo (no AI key, no Docker socket)

```bash
docker compose up --build      # LAZARUS_DEMO_MODE=restricted is the default
```

The restricted demo replays two recorded runs: a real LIVE run of `inventory-orders` with
gemini-3.5-flash-lite (every stage, including the AI-written application and its verification),
and the Controlled Demonstration - Seeded Defect (detect, minimize, repair). Nothing is executed.
Live mode (`make up-local`) runs everything for real.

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

## Verification engine (Stages 5 and 6)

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

## Configuration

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

## Quality gates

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

## Data migration

Generated applications include `scripts/migrate_sqlite_to_postgres.py`. It refuses a non-empty target,
checks every value against the PostgreSQL column type (SQLite is loosely typed), runs in one transaction,
and advances identity sequences. `--dry-run` validates everything and rolls back.

## Bundled samples

| ID | Name | Description |
|----|------|-------------|
| `inventory-orders` | Inventory & Orders | Python 2 inventory management with SQL injection vulnerabilities (recorded LIVE replay) |
| `inventory-orders-defective` | Controlled Demonstration - Seeded Defect | Same legacy app against a port with a deliberately planted integer-division defect (recorded replay) |
| `legacy-auth` | Legacy Authentication | Insecure MD5 password hashing and session management |
| `order-reporting` | Order Reporting | Legacy SQL reporting with Python 2 integer division issues |

## Project structure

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

## Makefile targets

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

## Demo video

`demo-video/` rebuilds the submission video from the running app: `demo-video/build.sh [voice_dir]` records each
scene in headless Chrome, timed to the narration in `demo-video/script.json`, and burns in captions. The recording
sheet is [`demo-video/VOICEOVER.md`](demo-video/VOICEOVER.md). Lines you have not recorded use text-to-speech
(`pip install edge-tts`). The video comes out at most 2:58.

## Built with Kiro (Kiroween — Resurrection)

Lazarus DB was built spec-first in Kiro. Everything Kiro used is in [`.kiro/`](.kiro):

- **Specs** — [`requirements.md`](.kiro/specs/requirements.md) (EARS requirements, `LDB-*` IDs),
  [`design.md`](.kiro/specs/design.md) (contracts, pipeline, sandbox, UI) and
  [`tasks.md`](.kiro/specs/tasks.md) (11 milestones, each with an acceptance test; every task maps to
  requirement IDs and records where the build deviated from the design and why).
- **Steering** — [`product.md`](.kiro/steering/product.md), [`structure.md`](.kiro/steering/structure.md),
  [`tech.md`](.kiro/steering/tech.md), [`security.md`](.kiro/steering/security.md) and
  [`verification.md`](.kiro/steering/verification.md) are always included. They hold the rules the agent
  must never break: every inferred business rule cites source evidence, verification is deterministic
  (no LLM judges equivalence), the legacy baseline is sealed, and claims stay within the tested scope.
- **Hooks** — the **Differential Guardian** ([`differential-guardian.json`](.kiro/hooks/differential-guardian.json))
  runs the fast unit and differential regression suite every time a file under `engine/` is saved, and
  tells the agent to fix the implementation rather than edit baselines, expected outputs or tests.
- **Specs as output** — Lazarus closes the loop: Stage 3 writes Kiro-compatible `requirements.md`,
  `design.md` and `tasks.md` for the resurrected application, exported under its own `.kiro/specs/`, so the
  next team can keep developing it in Kiro.
