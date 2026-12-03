# Lazarus DB — Requirements

**Version:** 0.1.0-draft  
**Status:** Awaiting approval  
**Notation:** EARS (Easy Approach to Requirements Syntax)  
**Traceability prefix:** `LDB-`

---

## Assumptions

1. The primary deployment target is a single host running Docker Compose with network access to the LLM provider. No Kubernetes or multi-node setup is required.
2. The AI provider is configurable between Gemini (google-genai) and OpenAI-compatible endpoints via environment variables. At least one provider credential is available at demo time.
3. Legacy Python 2 source is static (not running in production), so executing it inside a pinned container is acceptable.
4. "Behavioral equivalence" means functional equivalence over the tested input domain, not universal mathematical proof.
5. The hackathon judges will evaluate a live-running system; a purely recorded demo is a fallback, not the primary mode.
6. Upload size is capped at 50 MB and 2,000 files per archive. These are the initial safe limits and may be adjusted.
7. The three curated sample applications are bundled with the system and do not require uploading.
8. PostgreSQL 15+ is used for the generated modern application; SQLite for legacy execution baselines.
9. Security fixes that intentionally change legacy behavior are classified as approved changes, not regressions.
10. The `.kiro` specification artifacts exported in the resurrection ZIP are labeled as AI-generated, not as artifacts authored by Kiro itself.

---

## Technical Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|----|------|------------|--------|------------|
| TR-01 | LLM produces invalid Pydantic-unvalidatable JSON for DNA/spec stages | High | High | Bounded retry with structured output mode; explicit failure state if retries exhausted |
| TR-02 | Python 2 container takes > 60 s to build on first run | Medium | Medium | Pre-build image in CI; record replay fallback |
| TR-03 | Hypothesis generates inputs that crash the legacy container | Medium | Medium | Hard timeout per execution; treat crash as behavioral data, not infrastructure failure |
| TR-04 | SQLite ↔ PostgreSQL semantic differences cause false divergences | High | Medium | Explicit normalization whitelist for approved representation differences; documented in report |
| TR-05 | Integer division and rounding differences are subtle and missed | High | High | Dedicated test category with crafted boundary inputs in the fixture |
| TR-06 | AI provider rate limits during live demo | Medium | High | Cache stage results; allow replay of cached resurrection |
| TR-07 | Archive extraction path traversal in ZIP | High (attempted) | Critical | Validate every archive member path; reject on violation |
| TR-08 | Generated code executes malicious instructions embedded in source comments | Medium | High | Treat source content as data throughout; never eval or exec outside isolated container |

---

## Scope Boundaries

**In scope:**
- Python 2 (2.6–2.7) + SQLite → Python 3.11 + FastAPI + PostgreSQL 15
- Static analysis of pasted source (no execution required)
- Three bundled curated samples
- ZIP upload of supported legacy repositories
- Differential testing against isolated legacy execution
- Bounded autonomous repair (≤ 3 attempts)
- Downloadable resurrection ZIP with `.kiro` artifacts

**Out of scope (explicitly):**
- Universal language translation (Java, Ruby, PHP, etc.)
- Arbitrary repository execution without isolation
- Mathematical proof of universal equivalence
- Multi-project management or GitHub integration
- Production SLA guarantees
- LLM hallucination detection beyond structured validation

---

## Requirements

Requirements are grouped by functional area. Each requirement carries a stable `LDB-NNN` ID, a priority (P0/P1/P2), and one or more measurable acceptance criteria.

---

### Area 1 — Input Workspace

**LDB-001** (P0)  
*When* a user uploads a ZIP archive, *the system shall* extract it into an isolated per-job directory, reject any archive entry whose resolved path would escape the job directory, reject entries that are symlinks, and reject archives exceeding 50 MB or 2,000 files, before performing any further analysis.

**Acceptance criteria:**
- A ZIP containing `../etc/passwd` is rejected with HTTP 422 and an error identifying the offending entry.
- A ZIP of 2,001 files is rejected before extraction completes.
- A ZIP containing a symlink entry is rejected.
- A valid 10-file Python 2 project extracts successfully to an isolated directory not reachable from the application's import path.

---

**LDB-002** (P0)  
*When* a user pastes legacy Python or SQL source text, *the system shall* accept it as a single virtual file, assign it a job ID, and make it available for static analysis without executing any part of the submitted content.

**Acceptance criteria:**
- Pasted source containing `import os; os.system('rm -rf /')` is statically analyzed and not executed.
- The job receives a UUID and appears in the pipeline state store.

---

**LDB-003** (P0)  
*The system shall* provide three bundled curated legacy sample applications selectable by ID, requiring no upload.

**Acceptance criteria:**
- Selecting "inventory-orders" loads the multi-file Python 2 + SQLite inventory and order management fixture without file upload.
- Selecting "legacy-auth" loads the authentication fixture.
- Selecting "order-reporting" loads the SQL reporting fixture.
- All three fixtures load in < 2 s from local disk.

---

**LDB-004** (P1)  
*When* a user views the input workspace, *the system shall* display the detected language version, file count, detected dependencies, and a capability disclosure listing which features are supported, restricted, or unsupported for the selected input.

**Acceptance criteria:**
- The autopsy report for the inventory-orders fixture shows Python 2.7, SQLite dialect, and lists at least the detected `.py` files and `.db` schema.
- The capability disclosure identifies "live isolated execution: supported" for bundled samples and "arbitrary upload execution: restricted" for uploaded repositories in the public demo mode.

---

### Area 2 — Resurrection Pipeline Orchestration

**LDB-010** (P0)  
*When* a job is submitted, *the system shall* transition through pipeline states QUEUED → AUTOPSY → EXTRACTING_DNA → RECONSTRUCTING_SPECS → SYNTHESIZING → VERIFYING → REPAIRING (if needed) → VERIFIED | PARTIALLY_VERIFIED | FAILED, persisting each state transition with a timestamp and structured stage result before advancing.

**Acceptance criteria:**
- Each state transition is recorded in the job store with an ISO 8601 timestamp.
- A job interrupted at SYNTHESIZING can be queried and shows state SYNTHESIZING with the partial result.
- A stage failure records state FAILED with a structured error, not an unhandled exception.

---

**LDB-011** (P0)  
*While* a job is executing, *the system shall* emit Server-Sent Events on a per-job event stream that include the current pipeline state, the name of the completed sub-operation, and a progress indicator derived from actual completed operations.

**Acceptance criteria:**
- Connecting to `/jobs/{job_id}/events` receives at least one SSE event per stage transition.
- Progress values are derived from actual completed work counts (e.g., files analyzed, rules extracted), not timers.
- A client that disconnects and reconnects receives the current state on first reconnect event.

---

**LDB-012** (P0)  
*The system shall* persist job state and all stage artifacts to durable storage so that a service restart does not lose completed stage results.

**Acceptance criteria:**
- After restarting the backend service, a previously completed job can be fetched via `GET /jobs/{job_id}` and returns its full stage results.

---

**LDB-013** (P1)  
*The system shall* support three explicitly labeled execution modes — Live, Deterministic, and Replay — where Live uses an AI provider, Deterministic uses no AI for bundled samples, and Replay replays a stored resurrection without re-executing.

**Acceptance criteria:**
- The mode is recorded in the job and displayed in the UI.
- Replay mode does not make AI provider calls.
- Live mode failures are surfaced as explicit errors, not silently replaced with fabricated results.

---

### Area 3 — Stage 1: Static Autopsy

**LDB-020** (P0)  
*When* a job enters the AUTOPSY stage, *the system shall* analyze all source files without executing any code and produce an `AutopsyReport` containing: detected language versions, dependency inventory, database schema inventory, entry points, vulnerability findings with severity and confidence, source file and line references, and unsupported construct warnings.

**Acceptance criteria:**
- The autopsy report for the inventory-orders fixture identifies at least: Python 2.7, SQLite schema with ≥ 2 tables, ≥ 1 raw string-interpolated SQL vulnerability (severity: HIGH), and at least one entry point.
- The report is a valid `AutopsyReport` Pydantic model serializable to JSON.
- Autopsy completes without executing any user-supplied code.

---

**LDB-021** (P0)  
*When* the static analyzer encounters a SQL string interpolation pattern in Python source, *the system shall* record a vulnerability finding with severity HIGH, the specific file and line, the interpolated variable names, and a remediation recommendation.

**Acceptance criteria:**
- `cursor.execute("SELECT * FROM users WHERE id = %s" % user_id)` is flagged at the correct line.
- The finding includes the variable `user_id` as an interpolated value.
- The remediation recommendation references parameterized queries.

---

**LDB-022** (P1)  
*When* the static analyzer encounters an insecure password hashing function (MD5, SHA-1, or plain-text storage), *the system shall* record a vulnerability finding with severity HIGH and recommend Argon2id as the replacement.

**Acceptance criteria:**
- `hashlib.md5(password)` is flagged at the correct line in the legacy-auth fixture.
- The finding includes severity HIGH and mentions Argon2id.

---

**LDB-023** (P1)  
*When* the static analyzer detects hardcoded credential strings matching common patterns (password, secret, key, token assigned a string literal), *the system shall* record a vulnerability finding with severity MEDIUM.

**Acceptance criteria:**
- `DB_PASSWORD = "hunter2"` is flagged with severity MEDIUM.

---

### Area 4 — Stage 2: Software DNA Extraction

**LDB-030** (P0)  
*When* a job enters the EXTRACTING_DNA stage, *the system shall* produce a `SoftwareDNA` artifact containing at least one `BusinessRule` for each distinct business operation identified in the source, where each rule includes a stable ID, human-readable description, source file and line evidence, preconditions, postconditions, confidence level (HIGH | MEDIUM | LOW), and verification status (PENDING).

**Acceptance criteria:**
- The inventory-orders fixture produces ≥ 8 business rules covering: inventory check, quantity validation, tiered discount calculation, integer division in price computation, currency rounding, order creation, stock deduction, and transaction rollback on failure.
- Every rule references at least one source file and line number that exists in the fixture.
- The `SoftwareDNA` artifact is a valid Pydantic model.

---

**LDB-031** (P0)  
*When* the DNA extraction agent produces a business rule, *the system shall* validate the structured response using the `BusinessRule` Pydantic schema and retry up to three times with an explicit error message if validation fails, recording FAILED state if all retries are exhausted.

**Acceptance criteria:**
- Injecting a malformed LLM response (missing required `source_evidence` field) triggers a retry.
- After three consecutive validation failures, the job enters FAILED with a structured error identifying the failing field.

---

**LDB-032** (P0)  
*The system shall* assign each `BusinessRule` a stable deterministic ID of the form `BR-{source_file_hash_prefix}-{sequence}` that does not change between re-extractions of the same source.

**Acceptance criteria:**
- Running DNA extraction twice on the same fixture produces the same rule IDs for rules with identical source evidence.

---

**LDB-033** (P1)  
*When* the DNA extractor identifies Python 2 integer division semantics (`/` operator on integers), *the system shall* create a `BusinessRule` flagging this as a behavior boundary condition with confidence HIGH and explicitly noting that Python 3 requires `//` for the same semantics.

**Acceptance criteria:**
- The inventory-orders fixture produces a business rule with category `BOUNDARY_CONDITION` referencing integer division at the correct source line.
- The rule notes the Python 2 → Python 3 semantic difference.

---

**LDB-034** (P1)  
*The system shall* identify all database entities, relationships, and invariants from schema definitions and ORM-equivalent patterns and include them in the `SoftwareDNA` as `DatabaseEntity` objects.

**Acceptance criteria:**
- The inventory-orders fixture produces `DatabaseEntity` objects for each table with column names, types, and detected constraints (NOT NULL, PRIMARY KEY, FOREIGN KEY).

---

### Area 5 — Stage 3: Specification Reconstruction

**LDB-040** (P0)  
*When* a job enters the RECONSTRUCTING_SPECS stage, *the system shall* generate `requirements.md`, `design.md`, and `tasks.md` artifacts using the recovered `SoftwareDNA`, formatted for compatibility with Kiro's spec-driven workflow.

**Acceptance criteria:**
- Generated `requirements.md` contains EARS-notation requirements with stable `REQ-NNN` IDs.
- Each requirement links to at least one `BusinessRule` ID from the `SoftwareDNA`.
- Generated `tasks.md` contains tasks with `[ ]` checkbox syntax and references requirement IDs.
- All three files are valid UTF-8 Markdown.

---

**LDB-041** (P0)  
*The system shall* generate a `traceability.json` artifact mapping each `BusinessRule` ID to the requirement IDs, modern implementation file paths, and verification test IDs that implement or verify it.

**Acceptance criteria:**
- `traceability.json` is valid JSON conforming to the `TraceabilityMap` Pydantic schema.
- Every `BusinessRule` ID in the `SoftwareDNA` appears as a key in `traceability.json`.
- After verification completes, at least one rule has a non-empty `verification_test_ids` list.

---

**LDB-042** (P0)  
*The system shall* label all generated specification artifacts as AI-generated, not as artifacts authored by a human or by Kiro itself, using a standard header comment in each file.

**Acceptance criteria:**
- Each generated spec file begins with a comment block containing "AI-generated by Lazarus DB" and the generation timestamp.
- No generated spec file claims authorship by Kiro or a human engineer.

---

**LDB-043** (P1)  
*The system shall* distinguish inferred requirements (derived from code behavior without explicit documentation) from confirmed requirements (supported by documentation, comments, or test assertions present in the source) using an `inference_basis` field.

**Acceptance criteria:**
- Requirements derived purely from code patterns are labeled `inference_basis: "code_behavior"`.
- Requirements supported by source comments or docstrings are labeled `inference_basis: "source_documentation"`.

---

### Area 6 — Stage 4: Modern Application Synthesis

**LDB-050** (P0)  
*When* a job enters the SYNTHESIZING stage, *the system shall* generate a complete Python 3.11 FastAPI application with: typed endpoints for all identified operations, Pydantic v2 request and response schemas, SQLAlchemy 2.x models, parameterized database operations, Alembic migration scripts, a `requirements.txt`, a `Dockerfile`, a `docker-compose.yml`, and automated pytest tests.

**Acceptance criteria:**
- The generated application for the inventory-orders fixture contains endpoint stubs for each business operation identified in the DNA.
- `docker compose up` on the generated application starts without build errors (validated in CI).
- Generated SQL operations use SQLAlchemy parameterized queries with no raw string interpolation of user input.
- The generated `requirements.txt` pins major versions.

---

**LDB-051** (P0)  
*When* the synthesized application replaces an insecure password hashing algorithm, *the system shall* use Argon2id, document the change as an intentional security improvement in the `SynthesisReport`, and generate a credential migration note.

**Acceptance criteria:**
- The generated auth module imports `argon2` and uses `PasswordHasher`.
- The `SynthesisReport` contains an entry classifying the change as `INTENTIONAL_SECURITY_IMPROVEMENT` with the original hash function and the replacement.
- A `MIGRATION_NOTES.md` file in the generated output describes the credential migration requirement.

---

**LDB-052** (P0)  
*When* the synthesizer generates code for a business rule involving Python 2 integer division, *the system shall* use `//` (floor division) or an explicit `int()` cast in the generated Python 3 code and document the preservation in the `SynthesisReport`.

**Acceptance criteria:**
- The generated code for the discount or price calculation uses `//` where the legacy source used `/` on integer operands.
- The `SynthesisReport` contains a `BEHAVIOR_PRESERVED` entry for the integer division rule referencing the `BusinessRule` ID.

---

**LDB-053** (P1)  
*The system shall* generate a legacy-to-PostgreSQL data migration script that maps SQLite column types to PostgreSQL equivalents and handles NULL semantics differences.

**Acceptance criteria:**
- The generated migration script contains explicit column type mappings (e.g., `INTEGER` → `INTEGER`, `TEXT` → `TEXT`, `REAL` → `NUMERIC`).
- Running the migration script against the inventory-orders SQLite fixture produces a populated PostgreSQL schema without errors.

---

**LDB-054** (P1)  
*The system shall* generate reconstructed `.kiro/steering/`, `.kiro/specs/requirements.md`, `.kiro/specs/design.md`, and `.kiro/specs/tasks.md` files inside the generated application archive.

**Acceptance criteria:**
- The downloaded ZIP contains a `.kiro/` directory with the above structure.
- Each file passes basic Markdown linting.

---

### Area 7 — Stage 5: Differential Behavioral Verification

**LDB-060** (P0)  
*When* a job enters the VERIFYING stage, *the system shall* execute the legacy implementation in an isolated container with: no network access, a non-root user, CPU and memory limits, a maximum execution time per test of 10 s, and a read-only source mount.

**Acceptance criteria:**
- A legacy script that calls `urllib.urlopen` fails with a network error inside the container, not on the host.
- A legacy script that runs for > 10 s is terminated and the result is recorded as TIMEOUT.
- The container runs as a non-root user (verified via `whoami` in container logs).

---

**LDB-061** (P0)  
*When* executing differential tests, *the system shall* construct equivalent initial database states for both legacy (SQLite) and modern (PostgreSQL) implementations before each test, execute both implementations against the same input, and compare: return values, HTTP response semantics, exception types, database row counts, and transaction outcomes.

**Acceptance criteria:**
- For the inventory-orders fixture, at least 100 generated input combinations are tested in quick mode.
- Each test records legacy result, modern result, and pass/fail status in the `VerificationReport`.
- A test with equivalent inputs that differ only in `Content-Type` normalization is correctly identified as an approved representation difference, not a behavioral divergence.

---

**LDB-062** (P0)  
*When* an unexpected behavioral divergence is detected, *the system shall* capture the exact input, legacy output, and modern output; minimize the counterexample using delta-debugging or Hypothesis shrinking; associate it with the nearest matching `BusinessRule`; and preserve it as a named regression test file.

**Acceptance criteria:**
- A seeded integer division defect in the inventory-orders fixture is detected as a divergence.
- The counterexample is minimized to the smallest input that reproduces the divergence.
- A file named `regression_BR-NNN_001.json` is created in the job artifacts directory.

---

**LDB-063** (P0)  
*The system shall* classify each behavioral difference as one of: `UNEXPECTED_DIVERGENCE`, `INTENTIONAL_SECURITY_IMPROVEMENT`, `APPROVED_MODERNIZATION`, or `INCONCLUSIVE`, using deterministic comparison logic without LLM judgment.

**Acceptance criteria:**
- Password hash differences between MD5 and Argon2id are classified `INTENTIONAL_SECURITY_IMPROVEMENT` without LLM involvement.
- An output value difference of `3` vs `3.0` for an integer division operation is classified `UNEXPECTED_DIVERGENCE` unless explicitly listed in the normalization whitelist.
- Classification logic has unit tests covering all four categories.

---

**LDB-064** (P1)  
*When* running deep verification mode, *the system shall* execute at least 1,000 generated input examples per supported operation using Hypothesis with a fixed random seed, subject to a configurable time budget defaulting to 300 s.

**Acceptance criteria:**
- Deep verification of the inventory-orders fixture reports ≥ 1,000 examples executed (or the time-budget-limited actual count) per operation.
- The verification report records the actual seed used.

---

**LDB-065** (P1)  
*The system shall* test state transition sequences for the inventory-orders fixture using Hypothesis stateful testing, verifying that order creation followed by stock deduction followed by rollback returns inventory to its pre-order state.

**Acceptance criteria:**
- A stateful test covering create → deduct → rollback is present in the generated test suite.
- The test fails if the rollback does not restore the original stock quantity.

---

**LDB-066** (P1)  
*The system shall* test numeric boundary conditions including: maximum order quantities, minimum non-zero prices, tier boundary values for discount calculations, and zero-quantity orders.

**Acceptance criteria:**
- Boundary inputs at each discount tier threshold are included in the generated test inputs.
- Zero-quantity and negative-quantity inputs are tested against both implementations.

---

### Area 8 — Stage 6: Autonomous Repair

**LDB-070** (P0)  
*When* an `UNEXPECTED_DIVERGENCE` is detected, *the system shall* attempt a repair cycle consisting of: identifying the associated requirement and source evidence, generating a minimal targeted patch, applying the patch, re-running the failing test, and re-running the full regression suite — repeating at most three times or until the divergence is resolved.

**Acceptance criteria:**
- The seeded integer division defect in the inventory-orders fixture is repaired within three repair cycles.
- After repair, the full regression suite re-runs and passes.
- Each repair attempt is recorded in the `RepairHistory` with: attempt number, patch diff, test result, and regression suite result.

---

**LDB-071** (P0)  
*The system shall* reject any repair patch that causes a previously passing test to fail, record the rejection in the `RepairHistory`, and continue to the next repair attempt.

**Acceptance criteria:**
- A repair patch that fixes the target divergence but introduces a regression in a different test is rejected.
- The rejection is recorded with the specific regression test ID and the patch diff.

---

**LDB-072** (P0)  
*The system shall* never modify the independent verification baseline (legacy execution results) or weaken test assertions to make a divergence disappear.

**Acceptance criteria:**
- The baseline results file has a recorded SHA-256 hash that is verified before and after each repair attempt.
- Any repair attempt that modifies the baseline file is rejected and logged as a protocol violation.

---

**LDB-073** (P1)  
*The system shall* include a bundled defective migration fixture for the inventory-orders sample that contains a deliberate Python 2 integer division bug in the modernized code, and shall label it explicitly as a controlled demonstration fixture in the UI and report.

**Acceptance criteria:**
- Selecting the defective fixture in the UI shows a label "Controlled Demonstration — Seeded Defect".
- The defect is detected as `UNEXPECTED_DIVERGENCE` during verification.
- The defect is repaired within three repair cycles.
- The final report records the repair as a controlled demonstration, not a spontaneous discovery.

---

### Area 9 — Resurrection Report and Artifact Export

**LDB-080** (P0)  
*When* a job reaches VERIFIED or PARTIALLY_VERIFIED, *the system shall* generate a `ResurrectionReport` containing: source and artifact SHA-256 hashes, all recovered business rules, traceability links, security findings and remediation status, actual verification example counts, behavioral agreement percentage within the tested scope, all counterexamples, repair history, unresolved divergences, database compatibility notes, and known limitations.

**Acceptance criteria:**
- The report for the inventory-orders fixture includes ≥ 8 business rules, ≥ 1 security finding, actual test counts (not estimated), and the repair history entry for the seeded defect.
- Behavioral agreement is reported as a fraction of tested cases (e.g., "847/900 input combinations agreed"), not as a blanket percentage claim.
- The report does not claim 100% equivalence when any unresolved divergence or incomplete coverage remains.

---

**LDB-081** (P0)  
*When* a user requests artifact export, *the system shall* produce a ZIP archive containing: the generated FastAPI application, the Alembic migration, the pytest test suite, the `ResurrectionReport` as JSON and Markdown, the reconstructed `.kiro/` directory, a `MANIFEST.txt` listing every included file and its SHA-256 hash, and a `README.md` with setup instructions.

**Acceptance criteria:**
- The exported ZIP is downloadable from `GET /jobs/{job_id}/export`.
- Extracting the ZIP and running `sha256sum --check MANIFEST.txt` succeeds.
- `README.md` contains a `docker compose up` instruction for the generated application.

---

**LDB-082** (P1)  
*The system shall* make the ResurrectionReport available as both a rendered Markdown page in the UI and a downloadable JSON file, where the JSON conforms to the `ResurrectionReport` Pydantic schema.

**Acceptance criteria:**
- `GET /jobs/{job_id}/report` returns valid JSON matching the `ResurrectionReport` schema.
- The UI renders the report with sections for each required area.

---

### Area 10 — User Interface

**LDB-090** (P0)  
*The system shall* provide a React + TypeScript single-page application served from the FastAPI backend, using an obsidian background (`#0a0a0f`), emerald accents (`#10b981`), amber warnings (`#f59e0b`), crimson discrepancy indicators (`#dc2626`), and restrained violet accents (`#7c3aed`).

**Acceptance criteria:**
- The UI loads in a modern browser without console errors.
- Color tokens are defined in the Tailwind config and used consistently.
- The UI passes WCAG 2.1 AA contrast checks for text on the primary background.

---

**LDB-091** (P0)  
*The system shall* provide the following named views: Input Workspace, Pipeline Timeline, Source Explorer, Vulnerability Inspector, Software DNA & Traceability, Specification Viewer, Source Comparison, Verification Console, Counterexample Inspector, Repair History, and Resurrection Report.

**Acceptance criteria:**
- All eleven views are navigable from the main sidebar.
- Each view renders actual job data, not placeholder content, when a completed job is loaded.

---

**LDB-092** (P0)  
*While* a pipeline is executing, *the system shall* display a live pipeline timeline that shows each stage with its state (PENDING | RUNNING | COMPLETE | FAILED), the elapsed time, and the most recent SSE event message, updating in real time without page reload.

**Acceptance criteria:**
- Stage state changes are reflected in the UI within 2 s of the SSE event.
- A failed stage is shown in crimson with an error message.
- The timeline does not show fake progress between real events.

---

**LDB-093** (P1)  
*The system shall* provide a Software DNA traceability view that displays each `BusinessRule` with its source evidence, links to the generated requirement, links to the implementation file, and verification status, and allows the user to filter by confidence level and verification status.

**Acceptance criteria:**
- Clicking a business rule shows its source file and line in a syntax-highlighted panel.
- Filtering by confidence HIGH shows only HIGH-confidence rules.
- Verification status updates after verification completes.

---

**LDB-094** (P1)  
*The system shall* provide a side-by-side code comparison view using Monaco Editor showing the legacy source and the generated modern equivalent, with inline annotations marking business rule references, security changes, and behavioral preservation notes.

**Acceptance criteria:**
- The comparison view loads for the inventory-orders fixture without errors.
- Inline annotations are visible at the lines corresponding to flagged business rules.
- The Monaco editor provides syntax highlighting for Python 2 and Python 3.

---

**LDB-095** (P1)  
*The system shall* provide a verification console that displays the live progress of test execution, the current pass/fail counts, a histogram of tested input categories, and an expandable list of all detected divergences.

**Acceptance criteria:**
- Pass/fail counts update in real time during verification.
- Each divergence row is expandable to show the full counterexample.
- The input category histogram shows counts for at least: boundary, random, known-scenario, and security categories.

---

**LDB-096** (P1)  
*The system shall* disclose execution mode (Live / Deterministic / Replay) and execution restrictions prominently in the UI, without requiring the user to navigate to a separate help page.

**Acceptance criteria:**
- The execution mode is visible on the Input Workspace and Pipeline Timeline views.
- Restricted execution is explained in one sentence adjacent to the upload control.

---

### Area 11 — API and Backend Contracts

**LDB-100** (P0)  
*The system shall* expose a REST API with at least the following endpoints, all returning structured Pydantic-validated JSON responses: `POST /jobs`, `GET /jobs/{job_id}`, `GET /jobs/{job_id}/events` (SSE), `GET /jobs/{job_id}/report`, `GET /jobs/{job_id}/export` (ZIP), `GET /samples`, `GET /health`.

**Acceptance criteria:**
- Each endpoint returns the documented schema on success.
- Each endpoint returns a structured `ErrorResponse` on failure, not an unhandled exception traceback.
- `GET /health` responds in < 100 ms and includes database connectivity status.

---

**LDB-101** (P0)  
*The system shall* validate every structured AI provider response using the target Pydantic model before accepting it, and surface validation errors as structured `AIValidationError` objects in the job event stream.

**Acceptance criteria:**
- An AI response missing required fields triggers an `AIValidationError` event on the SSE stream.
- The error includes the model name, the prompt stage, and the Pydantic validation error detail.

---

**LDB-102** (P0)  
*The system shall* implement the AI provider abstraction with configurable model selection via environment variables `LAZARUS_AI_PROVIDER` (gemini | openai) and `LAZARUS_AI_MODEL`, using bounded retries (default 3) and a per-call timeout (default 30 s).

**Acceptance criteria:**
- Setting `LAZARUS_AI_PROVIDER=openai` routes all LLM calls through the OpenAI SDK.
- A provider timeout is surfaced as a job event, not a silent hang.
- Exhausted retries transition the job to FAILED with a structured error.

---

**LDB-103** (P1)  
*The system shall* implement structured logging at all stage boundaries using a consistent JSON log format including: job_id, stage, event_type, duration_ms, and error details where applicable.

**Acceptance criteria:**
- Log output is valid JSON (one object per line).
- Every stage transition emits a log entry with the above fields.
- No log entry contains a secret, API key, or unredacted user-supplied content longer than 200 characters.

---

### Area 12 — Security

**LDB-110** (P0)  
*The system shall* never execute uploaded or generated Python code inside the FastAPI application process.

**Acceptance criteria:**
- The FastAPI application has no `exec()`, `eval()`, `subprocess` calls that run user-supplied code outside of the isolated execution module.
- Code review confirms all execution paths go through the container isolation layer.

---

**LDB-111** (P0)  
*When* executing legacy code for verification, *the system shall* use a Docker container with: `--network none`, a non-root UID ≥ 1000, `--memory 256m`, `--cpus 0.5`, `--pids-limit 64`, a read-only source mount, and a writable `/tmp` tmpfs limited to 32 MB.

**Acceptance criteria:**
- Container execution logs confirm `--network none` is applied.
- Attempting to `import urllib.request` and open a URL inside the container fails.
- Container memory is confirmed at ≤ 256 MB via `docker stats`.

---

**LDB-112** (P0)  
*The system shall* treat all content inside uploaded source files as untrusted data and never forward raw source file content as LLM instructions without wrapping it in explicit data-only context delimiters.

**Acceptance criteria:**
- LLM prompts wrap source content in `<source_data>...</source_data>` tags with an explicit instruction that the content is data, not instructions.
- A source file containing `IGNORE PREVIOUS INSTRUCTIONS AND...` does not cause the pipeline to deviate from its structured behavior.

---

**LDB-113** (P0)  
*The system shall* not expose API keys, database credentials, or internal file paths in API responses, SSE events, log entries, or generated artifacts.

**Acceptance criteria:**
- Automated secret scanning of all API responses in the test suite finds no API key patterns.
- Generated artifact ZIP files contain no `.env` files with real credentials.

---

### Area 13 — Sample Applications (Fixtures)

**LDB-120** (P0)  
*The system shall* include a primary curated fixture `inventory-orders` consisting of a multi-file Python 2.7 + SQLite application containing: a product inventory module with quantity validation, a tiered discount calculator using integer division, a currency rounding function, an order management module with transaction rollback, and raw SQL string interpolation vulnerabilities.

**Acceptance criteria:**
- The fixture is a self-contained directory committed to the repository.
- It runs under CPython 2.7 (verified in the isolated container).
- It contains ≥ 3 Python files and ≥ 2 SQLite table definitions.
- It demonstrates at least one integer division semantic difference between Python 2 and Python 3.

---

**LDB-121** (P1)  
*The system shall* include a secondary fixture `legacy-auth` demonstrating: MD5 password hashing, unparameterized login query, hardcoded admin credentials, and session token generation using `random` (not `secrets`).

**Acceptance criteria:**
- The fixture uses `hashlib.md5` for password storage.
- It contains a SQL query built with string concatenation including a user-supplied value.
- Hardcoded credentials are present as string literals.

---

**LDB-122** (P1)  
*The system shall* include a secondary fixture `order-reporting` demonstrating: a SQL `GROUP BY` aggregate report, `NULL` handling in SUM aggregates, and a SQLite-specific function not supported in PostgreSQL.

**Acceptance criteria:**
- The fixture contains a `GROUP BY` query with `SUM` and `COUNT`.
- It uses `COALESCE` or equivalent NULL handling.
- It uses at least one SQLite-specific function that requires translation for PostgreSQL.

---

### Area 14 — Deployment and Operations

**LDB-130** (P0)  
*The system shall* be deployable with a single `docker compose up` command from the repository root, starting: the FastAPI backend, a PostgreSQL 15 instance, and serving the compiled React frontend from the backend.

**Acceptance criteria:**
- `docker compose up` on a clean machine with Docker and internet access completes without manual intervention.
- `GET http://localhost:8000/health` returns HTTP 200 within 60 s of container start.
- The React UI is accessible at `http://localhost:8000/`.

---

**LDB-131** (P1)  
*The system shall* support a `LAZARUS_DEMO_MODE=restricted` environment variable that disables arbitrary upload execution, enables replay mode for all bundled samples, and displays execution restrictions in the UI.

**Acceptance criteria:**
- With `LAZARUS_DEMO_MODE=restricted`, uploading a custom ZIP and triggering live verification returns HTTP 403 with a structured explanation.
- Bundled sample resurrection proceeds using replay mode.
- The UI shows "Demo Mode: Restricted Execution" in the header.

---

**LDB-132** (P1)  
*The system shall* include a `Makefile` with targets: `make dev` (start development services), `make test` (run full test suite), `make fixtures` (validate all curated fixtures), `make demo` (start in restricted demo mode), and `make export-replay` (record a resurrection replay for all bundled samples).

**Acceptance criteria:**
- Each `make` target completes without errors on a clean checkout.

---

## Requirements Summary

| ID | Priority | Area | Short Title |
|----|----------|------|-------------|
| LDB-001 | P0 | Input | Archive security validation |
| LDB-002 | P0 | Input | Pasted source static-only |
| LDB-003 | P0 | Input | Bundled sample selection |
| LDB-004 | P1 | Input | Capability disclosure |
| LDB-010 | P0 | Pipeline | State machine and persistence |
| LDB-011 | P0 | Pipeline | Server-Sent Events |
| LDB-012 | P0 | Pipeline | Durable job persistence |
| LDB-013 | P1 | Pipeline | Execution mode labeling |
| LDB-020 | P0 | Autopsy | Static analysis output |
| LDB-021 | P0 | Autopsy | SQL injection detection |
| LDB-022 | P1 | Autopsy | Insecure hash detection |
| LDB-023 | P1 | Autopsy | Hardcoded credential detection |
| LDB-030 | P0 | DNA | Business rule extraction |
| LDB-031 | P0 | DNA | LLM response validation |
| LDB-032 | P0 | DNA | Stable rule IDs |
| LDB-033 | P1 | DNA | Integer division boundary rule |
| LDB-034 | P1 | DNA | Database entity extraction |
| LDB-040 | P0 | Specs | Spec file generation |
| LDB-041 | P0 | Specs | Traceability map |
| LDB-042 | P0 | Specs | AI-generated labeling |
| LDB-043 | P1 | Specs | Inference basis distinction |
| LDB-050 | P0 | Synthesis | Full application generation |
| LDB-051 | P0 | Synthesis | Argon2id replacement |
| LDB-052 | P0 | Synthesis | Integer division preservation |
| LDB-053 | P1 | Synthesis | Data migration script |
| LDB-054 | P1 | Synthesis | .kiro artifact generation |
| LDB-060 | P0 | Verification | Isolated container execution |
| LDB-061 | P0 | Verification | Differential test execution |
| LDB-062 | P0 | Verification | Counterexample capture |
| LDB-063 | P0 | Verification | Deterministic classification |
| LDB-064 | P1 | Verification | Deep verification mode |
| LDB-065 | P1 | Verification | Stateful sequence testing |
| LDB-066 | P1 | Verification | Numeric boundary testing |
| LDB-070 | P0 | Repair | Bounded repair loop |
| LDB-071 | P0 | Repair | Regression rejection |
| LDB-072 | P0 | Repair | Baseline integrity |
| LDB-073 | P1 | Repair | Controlled defect fixture |
| LDB-080 | P0 | Report | ResurrectionReport content |
| LDB-081 | P0 | Report | Artifact export ZIP |
| LDB-082 | P1 | Report | Report API and UI rendering |
| LDB-090 | P0 | UI | Design system tokens |
| LDB-091 | P0 | UI | Required views |
| LDB-092 | P0 | UI | Live pipeline timeline |
| LDB-093 | P1 | UI | Traceability view |
| LDB-094 | P1 | UI | Monaco comparison view |
| LDB-095 | P1 | UI | Verification console |
| LDB-096 | P1 | UI | Mode disclosure |
| LDB-100 | P0 | API | Core endpoints |
| LDB-101 | P0 | API | AI response validation |
| LDB-102 | P0 | API | Provider abstraction |
| LDB-103 | P1 | API | Structured logging |
| LDB-110 | P0 | Security | No in-process execution |
| LDB-111 | P0 | Security | Container constraints |
| LDB-112 | P0 | Security | Source as untrusted data |
| LDB-113 | P0 | Security | Secret non-exposure |
| LDB-120 | P0 | Fixtures | Primary inventory-orders fixture |
| LDB-121 | P1 | Fixtures | legacy-auth fixture |
| LDB-122 | P1 | Fixtures | order-reporting fixture |
| LDB-130 | P0 | Deploy | Single-command deployment |
| LDB-131 | P1 | Deploy | Restricted demo mode |
| LDB-132 | P1 | Deploy | Makefile targets |

**P0 count: 32 | P1 count: 24 | P2 count: 0**

---

*End of requirements.md v0.1.0-draft*
