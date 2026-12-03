# Lazarus DB — Tasks

**Version:** 0.1.0-draft  
**Status:** Awaiting approval  
**Requires:** design.md v0.1.0-draft (approved)

---

## Organisation

Tasks are grouped into **milestones**. Each milestone is an independently testable vertical slice — completing it produces a system that runs and can be demonstrated, even if later milestones are not done. Tasks within a milestone are ordered by dependency. Every task maps to one or more requirement IDs.

Milestone completion is gated by an **acceptance test** listed at the top of the milestone. These tests are automated where possible and must pass before work on the next milestone begins.

**Priority key:** 🔴 P0 (essential) · 🟡 P1 (competitive polish) · ⚪ P2 (deferred)

---

## Milestone 1 — Skeleton: Running System with No Business Logic

**Goal:** A single `docker compose up` starts the backend and serves the React shell. The health endpoint returns 200. No pipeline logic is wired.

**Acceptance test:** `make test-m1` — curl `/health` returns `{"status":"ok","db":"ok"}` and the React app loads without console errors.

---

- [x] **T-01** 🔴 Initialise the repository structure
  - Create directory layout: `backend/`, `frontend/`, `fixtures/`, `replays/`, `.kiro/`.
  - Add `.gitignore`, `Makefile` with stub targets, `README.md`.
  - Add `docker-compose.yml` defining `backend` and `postgres` services as described in design §10.1.
  - Reqs: LDB-130

- [x] **T-02** 🔴 Bootstrap the FastAPI application
  - Create `backend/lazarus/main.py` with lifespan handler, CORS middleware, and static file mount for `../static`.
  - Implement `GET /health` returning `HealthResponse(status, db, timestamp)`.
  - Add `backend/requirements.txt` pinning FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x, alembic, psycopg2-binary, docker, google-genai, openai, hypothesis, pytest, httpx.
  - Reqs: LDB-100, LDB-130

- [x] **T-03** 🔴 Implement the job store (SQLite)
  - Create `backend/lazarus/store/` with `JobStore` using SQLAlchemy 2.x mapped classes.
  - Tables: `jobs` (job_id, stage, execution_mode, source_type, sample_id, source_hash, created_at, updated_at, error_json), `stage_results` (job_id, stage, status, artifact_json, completed_at).
  - Implement `create_job`, `get_job`, `update_stage`, `list_jobs`.
  - Reqs: LDB-010, LDB-012

- [x] **T-04** 🔴 Define all Pydantic contracts
  - Create `backend/lazarus/models/` with one file per contract group: `source.py`, `autopsy.py`, `dna.py`, `specs.py`, `synthesis.py`, `verification.py`, `repair.py`, `report.py`, `events.py`, `api.py`.
  - Every model from design §3 is implemented with field docstrings.
  - Add `tests/test_models.py` asserting round-trip JSON serialisation for each model using example data.
  - Reqs: LDB-010, LDB-030, LDB-040, LDB-061, LDB-070, LDB-080

- [x] **T-05** 🔴 Implement `POST /jobs` and `GET /jobs/{job_id}` stubs
  - `POST /jobs` accepts `JobRequest(source_type, sample_id|None, source_text|None)`, validates, creates a job in QUEUED state, returns `JobCreatedResponse(job_id)`.
  - `GET /jobs/{job_id}` returns the full `Job` model or 404.
  - `GET /samples` returns the three bundled sample metadata objects.
  - All error responses use `ErrorResponse(code, message, detail)`.
  - Reqs: LDB-100

- [x] **T-06** 🔴 Bootstrap the React + TypeScript frontend
  - Initialise Vite project with React, TypeScript, Tailwind CSS, Lucide icons.
  - Configure Tailwind with the design tokens from design §9.1 (obsidian, emerald, amber, crimson, violet).
  - Add React Router with stub routes for all 11 views from design §9.2.
  - Implement `AppLayout` with sidebar navigation and execution-mode disclosure banner.
  - Implement the Input Workspace view: sample selector, paste area, upload control (disabled with disclosure in demo mode), and a "Start Resurrection" button that calls `POST /jobs`.
  - Reqs: LDB-090, LDB-091, LDB-096

- [x] **T-07** 🔴 Write Makefile targets `make dev` and `make test`
  - `make dev`: starts `docker compose up` in development mode with volume mounts for live reload.
  - `make test`: runs `pytest backend/tests/ -v` and `npm test --prefix frontend` (if frontend tests exist).
  - Reqs: LDB-132

---

## Milestone 2 — Primary Fixture and Static Autopsy

**Goal:** Selecting the `inventory-orders` sample runs Stage 1 (Static Autopsy) and displays the `AutopsyReport` in the UI. No AI is called in this milestone.

**Acceptance test:** `make test-m2` — selecting `inventory-orders` and starting a job produces a valid `AutopsyReport` with ≥ 2 tables, ≥ 1 HIGH severity SQL injection finding, and at least one entry point. All findings reference correct file paths and line numbers.

---

- [x] **T-10** 🔴 Build the `inventory-orders` primary fixture
  - Create `fixtures/inventory-orders/` with ≥ 3 Python 2.7 files:
    - `inventory.py`: product table, `get_product(id)`, `update_stock(id, qty)`, quantity validation raising `ValueError` on negative.
    - `orders.py`: order table, `create_order(product_id, qty, unit_price)` with transaction, `cancel_order(order_id)` with rollback.
    - `pricing.py`: `calculate_discount(qty, unit_price)` using integer division for tier logic, `round_currency(amount)` using Python 2 banker's rounding equivalent.
    - `db.py`: SQLite connection, raw `cursor.execute(sql % args)` patterns.
    - `schema.sql`: `CREATE TABLE products (...)`, `CREATE TABLE orders (...)`.
    - `known_scenarios.json`: ≥ 10 hand-authored test inputs covering normal, boundary, and error cases.
  - Verify the fixture runs under CPython 2.7 (in the legacy executor container or locally if 2.7 available).
  - Reqs: LDB-120

- [x] **T-11** 🔴 Implement archive and paste ingestion
  - `ArchiveValidator`: validates ZIP entries against job root (path traversal, symlinks, size, count) as specified in design §6.2.
  - `SourceBundleBuilder`: extracts validated archive or paste into `{JOBS_ROOT}/{job_id}/source/`, builds `SourceBundle` with `root_hash`.
  - `SampleLoader`: reads bundled fixtures from `fixtures/` by sample ID, builds `SourceBundle`.
  - Add `tests/test_ingestion.py` with property-based tests for `ArchiveValidator` covering P1 (no-traversal) and P2 (stability) from design §11.1.
  - Reqs: LDB-001, LDB-002, LDB-003

- [x] **T-12** 🔴 Implement Stage 1: Static Autopsy (rule-based, no AI)
  - _Status: Also detects interpolated SQL built in a variable and executed later, and SQL inside SQLAlchemy `text()`._
  - `AutopsyAnalyzer.analyze(bundle: SourceBundle) → AutopsyReport`:
    - Language detection: Python version from `print` statement form, `//` floor division absence, `unicode`/`basestring` usage.
    - SQL schema extraction: parse `CREATE TABLE` statements using `sqlglot`.
    - Entry point detection: files with `if __name__ == "__main__"` or CLI argument parsing.
    - Vulnerability scanner — SQL injection: detect `cursor.execute(... % ...)` and `cursor.execute(... + ...)` patterns using Python `ast`.
    - Vulnerability scanner — insecure hash: detect `hashlib.md5`, `hashlib.sha1`, plain-text `password =` assignments.
    - Vulnerability scanner — hardcoded credentials: detect assignments where name contains `password`, `secret`, `token`, `key` and value is a string literal.
    - Unsupported construct detection: `urllib`, `urllib2`, `httplib`, `print` as statement.
  - Use Python `ast` for `.py` files; `sqlglot` for `.sql` files.
  - Reqs: LDB-020, LDB-021, LDB-022, LDB-023

- [x] **T-13** 🔴 Wire Stage 1 into the pipeline executor
  - Implement `PipelineExecutor` with `run_job(job_id)` that:
    - Loads the source bundle.
    - Calls `AutopsyAnalyzer.analyze()`.
    - Persists the `AutopsyReport` to the job store.
    - Transitions job state QUEUED → AUTOPSY → (next or FAILED).
  - Run the executor in a background `asyncio.Task` spawned by `POST /jobs`.
  - Reqs: LDB-010, LDB-011

- [x] **T-14** 🔴 Implement SSE event stream
  - `GET /jobs/{job_id}/events` returns an SSE stream.
  - `EventEmitter` publishes `PipelineEvent` objects to an in-memory per-job queue.
  - The SSE handler reads from the queue and formats events with `id:`, `event:`, `data:` fields.
  - Sends a HEARTBEAT event every 15 s.
  - Tracks `Last-Event-ID` for reconnect replay from an in-memory event buffer (last 100 events per job).
  - Add `tests/test_sse.py` asserting at least one STAGE_COMPLETE event is received for a completed Stage 1 run.
  - Reqs: LDB-011

- [x] **T-15** 🔴 Frontend: Pipeline Timeline and Source Explorer views
  - `usePipelineEvents(jobId)` hook: manages SSE connection with reconnect backoff as specified in design §9.3.
  - Pipeline Timeline view: renders each pipeline stage as a card showing state, elapsed time, and latest message. RUNNING stages pulse in emerald; FAILED stages render in crimson.
  - Source Explorer view: fetches `GET /jobs/{job_id}/source` (file list), renders a file tree; selecting a file fetches `GET /jobs/{job_id}/source/{path}` and displays it in a Monaco read-only editor.
  - Vulnerability Inspector view: renders `AutopsyReport.vulnerability_findings` as a table with severity badges, file links, and expandable remediation text.
  - Reqs: LDB-091, LDB-092

- [x] **T-16** 🟡 Frontend: Capability disclosure on Input Workspace
  - Display detected language, file count, and execution capability summary after `AutopsyReport` is available.
  - Show "Demo Mode: Restricted Execution" banner when `LAZARUS_DEMO_MODE=restricted`.
  - Reqs: LDB-004, LDB-096, LDB-131

---

## Milestone 3 — Software DNA Extraction

**Goal:** Stage 2 runs after Stage 1, calls the AI provider, and produces a validated `SoftwareDNA` with ≥ 8 business rules for the `inventory-orders` fixture. The DNA view is interactive in the UI.

**Acceptance test:** `make test-m3` — a full run of stages 1–2 on `inventory-orders` produces a `SoftwareDNA` with ≥ 8 `BusinessRule` objects, every rule has a source evidence reference that resolves to a valid file/line in the fixture, and all rule IDs are stable across two consecutive extractions.

---

- [x] **T-20** 🔴 Implement the AI provider abstraction
  - _Status: Gemini provider uses the older `google-generativeai` SDK (steering names `google-genai`); quota errors fail fast, optional RPM throttle, JSON mode. OpenAI provider is untested against the real API._
  - `AIProvider` protocol as specified in design §4.1.
  - `GeminiProvider`: wraps `google-genai` with structured output mode, bounded retry, and timeout.
  - `OpenAIProvider`: wraps `openai` SDK with JSON mode, bounded retry, and timeout.
  - `ProviderFactory.from_env()`: reads `LAZARUS_AI_PROVIDER` and `LAZARUS_AI_MODEL`, returns the appropriate instance.
  - `PromptBuilder.wrap_source(content, job_id, path)`: wraps source in `<source_data>` delimiters as specified in design §4.3.
  - Add `tests/test_ai_provider.py`: mock provider tests for retry logic, timeout handling, and validation error escalation.
  - Reqs: LDB-101, LDB-102, LDB-112

- [x] **T-21** 🔴 Implement Stage 2: Software DNA Extraction
  - `DNAExtractor.extract(autopsy: AutopsyReport, bundle: SourceBundle, provider: AIProvider) → SoftwareDNA`:
    - Constructs a staged prompt: system role, autopsy summary, wrapped source files.
    - Requests a `SoftwareDNA` JSON response from the provider.
    - Validates response with `SoftwareDNA.model_validate_json()`.
    - On validation failure, retries up to 3 times appending the validation error to the prompt.
    - After exhausted retries, raises `AIValidationError`.
    - Assigns stable rule IDs using `BR-{sha256(file_content)[:8]}-{seq:04d}`.
    - Emits PROGRESS events: one per extracted business rule batch.
  - Reqs: LDB-030, LDB-031, LDB-032, LDB-033, LDB-034

- [x] **T-22** 🔴 Wire Stage 2 into the pipeline executor
  - After Stage 1 completes, the executor transitions AUTOPSY → EXTRACTING_DNA and calls `DNAExtractor.extract()`.
  - Persists `SoftwareDNA` to job store.
  - Transitions to next stage or FAILED on error.
  - Reqs: LDB-010

- [x] **T-23** 🟡 Frontend: Software DNA & Traceability view
  - Fetches `GET /jobs/{job_id}/dna` and renders each `BusinessRule` as a card:
    - Rule ID, name, description, confidence badge (emerald = HIGH, amber = MEDIUM, violet = LOW).
    - Expandable source evidence panel: file path, line range, snippet in Monaco read-only editor.
    - Preconditions, postconditions, invariants as collapsible lists.
    - Verification status badge (PENDING / VERIFIED / DIVERGENT / INCONCLUSIVE).
  - Filter controls: by confidence level, by category, by verification status.
  - Reqs: LDB-091, LDB-093

- [x] **T-24** 🟡 Add `legacy-auth` and `order-reporting` secondary fixtures
  - `fixtures/legacy-auth/`: `auth.py` with `hashlib.md5` password hashing, SQL login query via string concatenation, hardcoded admin credentials, `random`-based session tokens. `known_scenarios.json` with ≥ 5 scenarios.
  - `fixtures/order-reporting/`: `reports.py` with a `GROUP BY` aggregate query, `COALESCE` NULL handling, and one SQLite-specific function (e.g. `strftime`). `known_scenarios.json` with ≥ 5 scenarios.
  - Both fixtures pass `AutopsyAnalyzer.analyze()` and produce valid `AutopsyReport` objects.
  - Reqs: LDB-121, LDB-122

---

## Milestone 4 — Specification Reconstruction

**Goal:** Stage 3 produces valid `requirements.md`, `design.md`, `tasks.md`, and `traceability.json` for the `inventory-orders` fixture. The Specification Viewer renders them. All artifacts are labelled as AI-generated.

**Acceptance test:** `make test-m4` — generated `requirements.md` contains ≥ 5 EARS requirements each linked to a `BusinessRule` ID; `traceability.json` validates against `TraceabilityMap`; every rule ID in the DNA appears as a key in the map.

---

- [x] **T-30** 🔴 Implement Stage 3: Specification Reconstruction
  - `SpecReconstructor.reconstruct(dna: SoftwareDNA, provider: AIProvider) → SpecArtifacts`:
    - Generates `requirements.md` with EARS notation, `REQ-NNN` IDs, and `BusinessRule` ID links.
    - Generates `design.md` covering the reconstructed application's architecture.
    - Generates `tasks.md` with checkbox syntax referencing requirement IDs.
    - Builds `TraceabilityMap` with all rule IDs from DNA and their linked requirement IDs.
    - Prepends the AI-generation header (`<!-- AI-generated by Lazarus DB ... -->`) to each Markdown file.
    - Marks every requirement with `inference_basis` from the DNA's `BusinessRule.inference_basis`.
  - Reqs: LDB-040, LDB-041, LDB-042, LDB-043

- [x] **T-31** 🔴 Wire Stage 3 into the pipeline executor
  - Transitions EXTRACTING_DNA → RECONSTRUCTING_SPECS.
  - Persists `SpecArtifacts` to job store.
  - Reqs: LDB-010

- [x] **T-32** 🟡 Frontend: Specification Viewer
  - Renders generated `requirements.md`, `design.md`, `tasks.md` as formatted Markdown (use `react-markdown` with syntax highlighting).
  - Tabs for each document.
  - Requirement IDs are hyperlinked to their corresponding business rule card in the DNA view.
  - Each document header shows the AI-generated disclaimer and generation timestamp.
  - Reqs: LDB-091, LDB-042

---

## Milestone 5 — Modern Application Synthesis

**Goal:** Stage 4 generates a complete FastAPI + PostgreSQL application for `inventory-orders`. `docker compose up` on the generated app starts without build errors. Integer division is preserved with `//`. Argon2id is used in the auth fixture's output.

**Acceptance test:** `make test-m5` — the generated application for `inventory-orders` builds and starts with `docker compose up`; SQL operations use no string interpolation; `SynthesisReport` contains a `BEHAVIOR_PRESERVED` entry for the integer division rule.

---

- [x] **T-40** 🔴 Implement Stage 4: Modern Application Synthesis
  - _Status: Done, with a changed design. The model writes only `app/core/*` (checked against the legacy signatures, contract v1) and `app/routers/main.py`. Everything else is deterministic (`lazarus/engine/appkit.py`): `app/main.py` with a DB-checking `/health`, Alembic migration derived from the translated schema, Dockerfile, compose, pinned requirements, and the generated HTTP contract tests. The earlier AI-written async layer was dropped because a real run showed it was dead or broken: the test file started with a code fence, startup never created the schema, and a route turned 45 into 45.0._
  - _Evidence: `lazarus/engine/appcheck.py` runs static checks (no interpolated SQL, Argon2id claim matches code, no weak hashing) and sandboxed checks (compile, import, Alembic builds exactly schema.sql twice and reverses, generated tests pass on PostgreSQL). Checks run after synthesis and again on the repaired copy when repair changed the code; the report shows both. `tests/test_appcheck.py` (12) seeds each failure kind; e2e tests cover a correct router, a float-coercing router (PARTIALLY_VERIFIED), and repair rechecks. Real gemini-3.5-flash-lite job 91dd3643 (2026-12-03): the as-written app failed its HTTP tests (POST /orders 500, `inserted_primary_key` on raw SQL); after repair all 5 checks passed. That job is still PARTIALLY_VERIFIED with 105 unexpected divergences (95 are the open DataError-vs-TypeError policy question)._
  - _Not done: typed per-endpoint Pydantic response schemas (routes deliberately return core values unchanged so the verified types survive); routes are checked for crashes and numeric fidelity, not differentially verified._
  - `ApplicationSynthesizer.synthesize(dna: SoftwareDNA, specs: SpecArtifacts, provider: AIProvider) → SynthesisResult`:
    - Generates typed FastAPI endpoints for each business operation in the DNA.
    - Generates Pydantic v2 request/response schemas.
    - Generates SQLAlchemy 2.x models with parameterized operations (no raw string interpolation).
    - Generates Alembic migration scripts.
    - Generates `requirements.txt`, `Dockerfile`, `docker-compose.yml`.
    - Generates pytest test stubs for each endpoint.
    - For every `BusinessRule` with integer division evidence, emits a `BEHAVIOR_PRESERVED` `SynthesisChange` and uses `//` in generated code.
    - For every insecure hash finding, emits an `INTENTIONAL_SECURITY_IMPROVEMENT` `SynthesisChange` and uses `argon2`.
    - Writes all files to `{JOBS_ROOT}/{job_id}/generated/`.
  - Reqs: LDB-050, LDB-051, LDB-052

- [x] **T-41** 🔴 Wire Stage 4 into the pipeline executor
  - Transitions RECONSTRUCTING_SPECS → SYNTHESIZING.
  - Persists `SynthesisResult` to job store.
  - Reqs: LDB-010

- [x] **T-42** 🟡 Generate data migration script and `.kiro` artifacts
  - _Status: Deterministic data migration script (`lazarus/engine/data_migration.py`) generated from the translated schema and tested against real PostgreSQL; `.kiro/` artifacts are exported._
  - `MigrationScriptGenerator.generate(dna: SoftwareDNA) → str`: produces a Python script that reads the SQLite fixture and writes to PostgreSQL, with explicit column type mappings.
  - Writes reconstructed `.kiro/steering/`, `.kiro/specs/requirements.md`, `.kiro/specs/design.md`, `.kiro/specs/tasks.md` into `{JOBS_ROOT}/{job_id}/generated/.kiro/`.
  - Reqs: LDB-053, LDB-054

- [x] **T-43** 🟡 Frontend: Source Comparison view
  - Monaco diff editor: legacy source on the left, generated modern equivalent on the right.
  - File selector to switch between source files.
  - Inline decoration annotations for business rule references, security changes (`INTENTIONAL_SECURITY_IMPROVEMENT` in amber), and preserved behavior (`BEHAVIOR_PRESERVED` in emerald).
  - Reqs: LDB-091, LDB-094

---

## Milestone 6 — Isolated Legacy Execution Infrastructure

**Goal:** The legacy executor Docker image is built and the execution broker can run a Python 2.7 script in a sandboxed container, returning structured results. No verification logic is wired yet.

**Acceptance test:** `make test-m6` — `ExecutionBroker.run_legacy(script, input_json)` returns a structured `ExecutionResult`; a script that calls `urllib.urlopen` fails with a network error; a script that runs > 10 s is terminated and `timed_out=True`.

---

- [x] **T-50** 🔴 Build the legacy executor Docker image
  - _Status: Done. Uses upstream python:2.7-slim and python:3.11-slim pinned by digest plus a read-only mounted harness (`lazarus/engine/harness_mount/harness.py`) instead of a custom image._
  - Create `backend/executor/Dockerfile.legacy` as specified in design §10.3.
  - Create `backend/executor/harness_py2.py`: reads `/input/test_input.json`, dynamically imports the target module from `/source/`, calls the specified function with the given arguments, writes `ExecutionResult`-compatible JSON to `/output/result.json`. Handles exceptions, records exception type and message.
  - Add the image build to `docker-compose.yml` as a named image `lazarus-legacy-executor`.
  - Reqs: LDB-060, LDB-111

- [x] **T-51** 🔴 Implement the Execution Broker
  - _Status: Done (`lazarus/engine/runner.py`). Deviation: the modern side runs a module-level Python 3 port through the same harness, not the synthesized FastAPI app over HTTP + PostgreSQL. no-new-privileges is probed at startup; hosts that reject it need an explicit opt-out that is recorded in reports._
  - `ExecutionBroker.run_legacy(job_id, source_dir, function_ref, input_data, timeout_s=10) → ExecutionResult`:
    - Writes `test_input.json` to a temp host directory.
    - Launches the `lazarus-legacy-executor` container with constraints from design §6.1.
    - Waits for container exit up to `timeout_s`; kills and records `timed_out=True` if exceeded.
    - Reads `/output/result.json` from the output tmpfs via `docker cp`.
    - Removes the container.
    - Returns `ExecutionResult`.
  - `ExecutionBroker.run_modern(job_id, generated_dir, endpoint, input_data, timeout_s=10) → ExecutionResult`:
    - Starts the generated application container on a local-only network with PostgreSQL.
    - Makes an HTTP request to the specified endpoint.
    - Captures response, database state snapshot, and any exception.
    - Stops and removes the container.
  - Add `tests/test_execution_broker.py` with integration tests for timeout, network isolation, and OOM handling.
  - Reqs: LDB-060, LDB-061, LDB-111

- [x] **T-52** 🟡 Implement structured logging
  - _Status: JSON logs with redaction and 200-char truncation (`lazarus/logging_config.py`, `lazarus/security.py`); tested on real job runs._
  - Configure `structlog` or stdlib `logging` with JSON formatter.
  - Log all stage transitions with `job_id`, `stage`, `event_type`, `duration_ms`.
  - Redact any log value exceeding 200 characters with `[REDACTED: N chars]`.
  - Add `tests/test_logging.py` asserting no log entry contains a secret pattern.
  - Reqs: LDB-103, LDB-113

---

## Milestone 7 — Differential Verification Engine

**Goal:** Stage 5 runs differential tests against the `inventory-orders` fixture, produces a `VerificationReport` with ≥ 100 examples, and detects the seeded integer division defect in the `inventory-orders-defective` fixture as an `UNEXPECTED_DIVERGENCE`.

**Acceptance test:** `make test-m7` — verification of `inventory-orders` (correct) produces ≥ 100 examples with 0 unexpected divergences; verification of `inventory-orders-defective` detects ≥ 1 unexpected divergence at the integer division operation; the counterexample is saved as a regression file.

---

- [x] **T-60** 🔴 Build the `inventory-orders-defective` fixture
  - _Status: Done as `fixtures/modern/inventory-orders-defective/` (legacy source is the unmodified inventory-orders fixture). Labelled Controlled Demonstration - Seeded Defect._
  - Copy `inventory-orders` to `fixtures/inventory-orders-defective/`.
  - Introduce a deliberate defect in the generated modern application: use `/` instead of `//` for the tier discount calculation (Python 3 float division), causing a discrepancy for inputs where integer division truncates.
  - Add a `FIXTURE_METADATA.json` with `is_controlled_demonstration: true` and `seeded_defect_description`.
  - Reqs: LDB-073

- [x] **T-61** 🔴 Implement the comparison engine
  - _Status: Done (`lazarus/engine/compare.py`). Type-strict; normalizations and intentional changes come only from the hand-written `policy.json`. The design's int/float normalization was not adopted because it would hide the target defect class._
  - `ComparisonEngine.compare(legacy: ExecutionResult, modern: ExecutionResult, approved_changes: list[SynthesisChange]) → DivergenceClassification`:
    - Applies normalisation whitelist (approved representation differences).
    - Checks structural equality.
    - Looks up `SynthesisChange` list for intentional/approved classification.
    - Returns one of the four `DivergenceClassification` values.
    - Never calls the AI provider.
  - Add `tests/test_comparison_engine.py` with unit tests for all four classifications and each normalisation whitelist entry.
  - Reqs: LDB-063

- [x] **T-62** 🔴 Implement the counterexample minimizer
  - _Status: Done (`lazarus/engine/minimize.py`). Batched greedy delta debugging executed in the sandbox; Hypothesis is used for generation only._
  - `CounterexampleMinimizer.minimize(input_data, legacy_fn, modern_fn) → dict`:
    - For Hypothesis-generated inputs: Hypothesis shrinking handles this automatically via `@given`.
    - For JSON inputs: delta-debugging pass as described in design §5.4.
    - Returns the minimal input that still reproduces the divergence.
  - Saves the minimized counterexample to `{JOBS_ROOT}/{job_id}/regressions/regression_{rule_id}_{seq}.json`.
  - Reqs: LDB-062

- [x] **T-63** 🔴 Implement Stage 5: Differential Verification
  - _Status: Done (`lazarus/engine/verifier.py`). Reports executed counts per operation and per input category._
  - `VerificationEngine.verify(synthesis: SynthesisResult, dna: SoftwareDNA, bundle: SourceBundle, mode: Literal["quick","deep"]) → VerificationReport`:
    - Constructs equivalent SQLite and PostgreSQL initial database states from fixture `schema.sql` and seed data.
    - Loads and runs known scenarios from `known_scenarios.json`.
    - Generates boundary inputs for each numeric business rule.
    - Runs Hypothesis `@given` strategies for quick (100) or deep (1,000 / budget) mode.
    - For each test case: calls `ExecutionBroker.run_legacy` and `ExecutionBroker.run_modern`, calls `ComparisonEngine.compare`.
    - On `UNEXPECTED_DIVERGENCE`: calls `CounterexampleMinimizer.minimize`, saves regression file, associates the nearest `BusinessRule`.
    - Emits PROGRESS events every 10 test cases.
    - Records `random_seed`, `baseline_hash`, `budget_exhausted`.
  - Reqs: LDB-061, LDB-062, LDB-063, LDB-064

- [x] **T-64** 🔴 Wire Stage 5 into the pipeline executor
  - _Status: Done. Unapproved inputs end in PARTIALLY_VERIFIED with an explicit 'not performed' reason. Jobs still need a working AI provider for Stages 2-4 before Stage 5 runs; `python -m lazarus.engine` runs Stages 5-6 without AI._
  - Transitions SYNTHESIZING → VERIFYING.
  - After verification, computes and stores `baseline_hash`.
  - If `UNEXPECTED_DIVERGENCE` count > 0, transitions to REPAIRING; else to VERIFIED or PARTIALLY_VERIFIED.
  - Reqs: LDB-010

- [x] **T-65** 🟡 Implement stateful sequence testing
  - _Status: Done as seeded multi-step sequences with per-step database snapshots plus independent invariants (`lazarus/engine/invariants.py`), not a RuleBasedStateMachine._
  - `StatefulOrderTest` (`hypothesis.stateful.RuleBasedStateMachine`) for `inventory-orders`:
    - State machine covers ADD_ITEM → APPLY_DISCOUNT → CREATE_ORDER → DEDUCT_STOCK → COMMIT/ROLLBACK.
    - Invariant: after ROLLBACK, stock equals pre-order stock.
    - Runs against both legacy and modern implementations.
  - Reqs: LDB-065

- [x] **T-66** 🟡 Implement numeric boundary input generation
  - _Status: Done (`generators.boundary_cases`)._
  - `BoundaryInputGenerator.generate(rule: BusinessRule) → list[dict]`:
    - Extracts numeric fields from rule inputs.
    - Generates inputs at tier boundaries from discount rule postconditions.
    - Generates zero, negative, and MAX_INT values for quantity fields.
    - Generates integer division boundary pairs where `a/b ≠ a//b`.
  - Reqs: LDB-066

- [x] **T-67** 🟡 Frontend: Verification Console
  - Live pass/fail counters updated by SSE events.
  - Input category histogram (boundary / random / known-scenario / security) using a simple bar chart (no chart library dependency; pure CSS or SVG).
  - Expandable divergence list: each row shows operation, input summary, legacy vs modern output diff, classification badge.
  - Reqs: LDB-091, LDB-095

- [x] **T-68** 🟡 Frontend: Counterexample Inspector
  - Lists all regression files from `GET /jobs/{job_id}/counterexamples`.
  - Each entry: rule ID, operation, minimized input as formatted JSON, legacy result, modern result, classification.
  - "Copy as pytest fixture" button that generates a Python `@pytest.mark.parametrize` snippet.
  - Reqs: LDB-091

---

## Milestone 8 — Autonomous Repair Loop

**Goal:** Stage 6 detects the seeded defect in `inventory-orders-defective`, repairs it within 3 attempts, and produces a `RepairReport`. The Repair History view shows the patch diff and test results.

**Acceptance test:** `make test-m8` — running the full pipeline on `inventory-orders-defective` reaches VERIFIED after Stage 6; the `RepairReport` shows the defect resolved within 3 attempts; a repair that introduces a regression is rejected and recorded.

---

- [x] **T-70** 🔴 Implement Stage 6: Autonomous Repair
  - _Status: Done (`lazarus/engine/repair.py`). Deterministic rule-based proposer (not AI) and AI proposer share one gate; a held-out seed is evaluated after repair._
  - `RepairAgent.repair(divergences: list[TestCase], synthesis: SynthesisResult, dna: SoftwareDNA, provider: AIProvider, max_attempts: int = 3) → RepairReport`:
    - For each `UNEXPECTED_DIVERGENCE` test case:
      1. Locates the associated `BusinessRule` and `SourceEvidence`.
      2. Builds a repair prompt: failing test case, expected vs actual output, relevant generated code, source evidence, requirement from specs. All source wrapped in `<source_data>` delimiters.
      3. Requests a minimal patch diff from the provider.
      4. Applies the patch to the generated file.
      5. Re-runs the failing test via the `ExecutionBroker`.
      6. If target test passes: re-runs the full regression suite (all known scenarios + saved regression files).
      7. If regression introduced: rejects the patch, restores the file, records rejection with regression test IDs.
      8. If all pass: records resolution, moves to next divergence.
      9. Repeats up to `max_attempts`.
    - Verifies `baseline_hash` before each attempt cycle (design §5.6).
    - Emits a PROGRESS event per attempt.
  - Reqs: LDB-070, LDB-071, LDB-072

- [x] **T-71** 🔴 Wire Stage 6 into the pipeline executor
  - _Status: Done. Final verification re-reads the sealed baseline; it is never re-run or rewritten._
  - Transitions VERIFYING → REPAIRING when divergences exist.
  - After repair, re-runs Stage 5 on the patched application and updates `VerificationReport`.
  - Transitions to VERIFIED (0 unresolved divergences), PARTIALLY_VERIFIED (some remain), or FAILED (repair agent error).
  - Reqs: LDB-010

- [x] **T-72** 🟡 Frontend: Repair History view
  - Renders each `RepairAttempt` as a timeline entry:
    - Attempt number, target test ID, associated rule ID.
    - Patch diff rendered in a Monaco diff editor (read-only).
    - Target test result badge (PASSED / FAILED).
    - Regression suite result badge.
    - Rejection reason if rejected.
  - Shows controlled demonstration label when `Job.is_controlled_demonstration` is true.
  - Reqs: LDB-091, LDB-073

---

## Milestone 9 — Resurrection Report and Artifact Export

**Goal:** Completing any pipeline produces a downloadable `ResurrectionReport` and a ZIP archive containing the full generated application, tests, `.kiro` directory, and manifest. The Report view renders all sections.

**Acceptance test:** `make test-m9` — `GET /jobs/{job_id}/export` returns a valid ZIP; `sha256sum --check MANIFEST.txt` passes inside the extracted ZIP; the `ResurrectionReport` JSON validates against the Pydantic schema; behavioral agreement is stated as a fraction, not a blanket percentage.

---

- [x] **T-80** 🔴 Implement `ResurrectionReport` generation
  - `ReportGenerator.generate(job: Job) → ResurrectionReport`:
    - Collects all stage artifacts from the job store.
    - Computes SHA-256 for each generated file and the source bundle.
    - Populates `VerificationSummary` with fraction-form agreement (`agreed/total`) and sets `is_complete_equivalence_claimed=False` whenever any divergence or untested operation exists.
    - Sets `is_controlled_demonstration` from fixture metadata.
    - Collects all `RepairAttempt` records.
  - Reqs: LDB-080

- [x] **T-81** 🔴 Implement artifact export ZIP
  - `ArtifactExporter.export(job: Job) → bytes`:
    - Collects all `GeneratedFile` objects from `SynthesisResult`.
    - Adds `ResurrectionReport` as `report.json` and `report.md` (Markdown-rendered).
    - Adds `.kiro/` directory contents.
    - Generates `MANIFEST.txt` with `sha256  filename` lines for every included file.
    - Generates `README.md` with `docker compose up` instructions.
    - Returns the ZIP as bytes; never includes real credentials or `.env` files.
  - `GET /jobs/{job_id}/export` streams the ZIP with `Content-Disposition: attachment`.
  - Reqs: LDB-081

- [x] **T-82** 🟡 Frontend: Resurrection Report view
  - Renders all `ResurrectionReport` sections as named panels:
    - Executive Summary (business rules count, verification fraction, security findings count, repair count).
    - Business Rules table with traceability links.
    - Security Findings and Remediations.
    - Verification Results (fraction bar, category breakdown).
    - Counterexamples (links to Counterexample Inspector).
    - Repair History (links to Repair History view).
    - Unresolved Issues (crimson).
    - Known Limitations.
    - Artifact Hashes table.
  - "Download Report JSON" and "Download Application ZIP" buttons.
  - Reqs: LDB-082, LDB-091

---

## Milestone 10 — Execution Modes, Demo Reliability, and Polish

**Goal:** All three execution modes (Live, Deterministic, Replay) work and are labelled correctly. The public demo operates reliably in restricted mode. All Makefile targets pass. UI polish meets the design system specification.

**Acceptance test:** `make test-m10` — `LAZARUS_DEMO_MODE=restricted` blocks upload execution with HTTP 403 and runs bundled samples via replay; all `make` targets complete without errors; WCAG contrast check passes for all text/background pairings in the design system.

---

- [x] **T-90** 🟡 Implement Replay mode
  - `make export-replay`: runs all three samples in LIVE mode, serialises all stage results to `replays/{sample_id}/`.
  - `ReplayExecutor.run(job_id, sample_id)`: reads from `replays/{sample_id}/`, emits SSE events at realistic intervals, makes no AI or Docker calls.
  - Reqs: LDB-013, LDB-131

- [x] **T-91** 🟡 Implement Deterministic mode
  - For bundled samples with pre-computed known scenarios, runs Stage 5 (verification) using only the `known_scenarios.json` file and no AI calls.
  - Marks the job as `execution_mode=DETERMINISTIC`.
  - Reqs: LDB-013

- [x] **T-92** 🟡 Implement restricted demo mode
  - `DemoModeGuard` middleware: when `LAZARUS_DEMO_MODE=restricted`, blocks `POST /jobs` with `source_type=upload` or `execution_requested=true` and returns HTTP 403 with `ErrorResponse`.
  - Forces sample jobs to REPLAY mode.
  - Reqs: LDB-131

- [x] **T-93** 🟡 Finalise Makefile targets
  - `make fixtures`: runs `AutopsyAnalyzer.analyze()` on all three fixtures and asserts the expected finding counts.
  - `make demo`: starts `docker compose up` with `LAZARUS_DEMO_MODE=restricted`.
  - `make export-replay`: runs live pipeline for all samples, writes to `replays/`.
  - Reqs: LDB-132

- [x] **T-94** 🟡 UI polish and contrast validation
  - _Status: Contrast is enforced by `frontend/scripts/check-contrast.mjs` (runs on every build) rather than a PostCSS plugin. axe-core audit: 0 violations on 42 page/width combinations. Not tested with a screen reader._
  - Add `postcss-contrast-ratio` plugin; fail the build if any text/background pairing fails WCAG 2.1 AA.
  - Audit all 11 views for placeholder content — replace with real data or a "no data" empty state with a contextual message.
  - Add controlled demonstration label ("Controlled Demonstration — Seeded Defect") to the Input Workspace when the defective fixture is selected.
  - Add execution mode badge to the navigation header (Live / Deterministic / Replay).
  - Reqs: LDB-090, LDB-073, LDB-096

- [x] **T-95** 🟡 Security regression testing
  - _Status: `tests/test_security.py`: hostile archives (incl. zip bombs), prompt-wrapper breakout, key/host-path leakage in every endpoint, interpolated SQL in generated code._
  - Add `tests/test_security.py`:
    - Asserts `ArchiveValidator` rejects all traversal patterns (parametrized with ≥ 10 payloads).
    - Asserts no API response body in the full test suite contains a secret pattern (regex for common API key shapes, `password=`, `PRIVATE KEY`).
    - Asserts the generated application's SQL operations contain no `%` or `+` string concatenation with request-derived values.
  - Reqs: LDB-110, LDB-112, LDB-113

---

## Milestone 11 — Integration and End-to-End Validation

**Goal:** A complete end-to-end run from `inventory-orders` sample selection through VERIFIED state passes all acceptance tests. The system is ready for hackathon demonstration.

**Acceptance test:** `make test` passes all unit, integration, and acceptance tests. `docker compose up` from a clean checkout starts the full system. Selecting `inventory-orders` in the UI and clicking "Start Resurrection" reaches VERIFIED in under 10 minutes in LIVE mode.

---

- [x] **T-100** 🔴 End-to-end integration test
  - _Status: Runs the full LIVE pipeline with a scripted stand-in for the AI (labelled as such); real-model runs were done by hand._
  - `tests/test_e2e.py`:
    - `POST /jobs` with `sample_id=inventory-orders`.
    - Polls `GET /jobs/{job_id}` until stage is VERIFIED, PARTIALLY_VERIFIED, or FAILED (timeout 15 min).
    - Asserts stage is VERIFIED or PARTIALLY_VERIFIED (not FAILED).
    - Asserts `SoftwareDNA` has ≥ 8 rules.
    - Asserts `VerificationReport` has ≥ 100 examples.
    - Asserts `ResurrectionReport` does not claim 100% equivalence unless all operations tested and 0 divergences.
    - Downloads and validates the export ZIP (MANIFEST.txt hash check).
  - Reqs: LDB-010, LDB-030, LDB-061, LDB-080, LDB-081

- [x] **T-101** 🔴 End-to-end defect detection test
  - `tests/test_e2e_defect.py`:
    - Runs the full pipeline on `inventory-orders-defective`.
    - Asserts ≥ 1 `UNEXPECTED_DIVERGENCE` is detected at Stage 5.
    - Asserts Stage 6 produces ≥ 1 `RepairAttempt`.
    - Asserts the final stage is VERIFIED (defect repaired) or PARTIALLY_VERIFIED (repair attempted).
    - Asserts the `ResurrectionReport` labels the job as a controlled demonstration.
  - Reqs: LDB-073, LDB-070, LDB-080

- [x] **T-102** 🟡 PostgreSQL integration test for generated application
  - _Status: Done. Every LIVE job runs the generated app's own tests against PostgreSQL in the sandbox (`runner.run_appcheck`, image `lazarus-modern-runtime:2`): each route is called on a fresh and an accumulated database, any 5xx fails, and a number re-typed relative to the verified core fails. The AST scan for interpolated SQL is part of the static checks._
  - _Manual run, 2026-12-03, on the repaired Gemini app of job d4e73708: `docker compose up --build` of the generated Dockerfile and compose file; Alembic applied revision 0001; `/health`, product and order routes answered (409 with the legacy message on insufficient stock); `scripts/migrate_sqlite_to_postgres.py legacy.db "$DATABASE_URL"` did a dry run, migrated 4 products, refused a second run, and new ids continued at 5. That run found two bugs, now fixed with regression tests in `tests/test_data_migration.py`: the script rejected the app's own `postgresql+psycopg://` URL, and its error message printed the password._
  - _Not automated: the compose stack itself (`docker compose up`) is not run by the test suite; the sandbox runs the same app, migration and tests without compose._
  - `tests/test_generated_app.py`:
    - Runs `docker compose up` on the generated `inventory-orders` application.
    - Executes the data migration script against the fixture SQLite database.
    - Calls each FastAPI endpoint and asserts HTTP 200 for valid inputs.
    - Asserts no SQL string interpolation in the generated source (AST scan).
  - Reqs: LDB-050, LDB-053

- [x] **T-103** 🟡 Correctness property tests
  - _Status: `tests/test_properties.py` covers P1-P8 (P5 on the sandbox-free runner); mutation-checked._
  - `tests/test_properties.py` with Hypothesis tests for all eight correctness properties from design §11:
    - P1: Archive extraction never escapes job root.
    - P2: Archive validation rejects before extraction.
    - P3: Rule ID stability (same source → same IDs).
    - P4: Baseline hash invariance.
    - P5: Repair non-regression (accepted patches never reduce passing count).
    - P6: Classification determinism.
    - P7: Traceability completeness.
    - P8: Agreement reporting honesty.
  - Reqs: LDB-032, LDB-063, LDB-071, LDB-072, LDB-080

---

## Task Summary

| Milestone | Tasks | P0 | P1 | Description |
|-----------|-------|----|----|-------------|
| M1 Skeleton | T-01 to T-07 | 7 | 0 | Running system, health, job store, frontend shell |
| M2 Autopsy | T-10 to T-16 | 5 | 1 | Primary fixture, static analysis, SSE, source explorer |
| M3 DNA | T-20 to T-24 | 3 | 2 | AI provider, DNA extraction, traceability view, secondary fixtures |
| M4 Specs | T-30 to T-32 | 2 | 1 | Spec generation, traceability map, spec viewer |
| M5 Synthesis | T-40 to T-43 | 2 | 2 | App generation, integer division, Argon2id, Monaco diff |
| M6 Execution | T-50 to T-52 | 2 | 1 | Legacy executor image, execution broker, structured logging |
| M7 Verification | T-60 to T-68 | 5 | 4 | Comparison engine, counterexamples, verification console |
| M8 Repair | T-70 to T-72 | 2 | 1 | Repair loop, regression rejection, repair history view |
| M9 Report | T-80 to T-82 | 2 | 1 | ResurrectionReport, export ZIP, report view |
| M10 Polish | T-90 to T-95 | 0 | 6 | Execution modes, demo mode, Makefile, security tests |
| M11 E2E | T-100 to T-103 | 2 | 2 | Integration tests, defect detection, property tests |
| **Total** | **46** | **32** | **21** | |

---

*End of tasks.md v0.1.0-draft*
