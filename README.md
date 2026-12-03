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
export LAZARUS_AI_MODEL=gemini-1.5-pro   # or e.g. "gpt-4o"
export LAZARUS_AI_API_KEY=your-key-here

# Start everything
docker compose up --build

# The API is now available at http://localhost:8000
# Health check: curl http://localhost:8000/health
```

### Run in demo mode (no AI key required)

```bash
LAZARUS_DEMO_MODE=demo docker compose up --build
```

Demo mode uses pre-recorded replays for the three bundled sample applications.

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
| `inventory-orders` | Inventory & Orders | Python 2 inventory management with SQL injection vulnerabilities |
| `legacy-auth` | Legacy Authentication | Insecure MD5 password hashing and session management |
| `order-reporting` | Order Reporting | Legacy SQL reporting with Python 2 integer division issues |

## Project structure

```
lazarus-db/
├── backend/          # FastAPI application
│   ├── lazarus/      # Main package
│   │   ├── ai/       # AI provider abstraction
│   │   ├── api/      # FastAPI routers
│   │   ├── execution/# Isolated execution engine
│   │   ├── models/   # Pydantic data contracts
│   │   ├── pipeline/ # Stage implementations
│   │   └── store/    # Job persistence
│   └── tests/        # pytest test suite
├── frontend/         # React + TypeScript + Vite UI
├── fixtures/         # Bundled legacy sample applications
├── replays/          # Pre-recorded execution replays
└── docker-compose.yml
```

## Makefile targets

```bash
make dev          # Start backend in reload mode
make test         # Run all tests
make test-m1      # Run Milestone 1 tests
make fixtures     # Validate fixture applications
make demo         # Start in demo/replay mode
make export-replay # Export latest run as a replay
```
