.PHONY: dev test test-fast test-engine test-e2e engine-images fixtures verify-benchmark verify-demo \
        export-replay demo up-local frontend clean-sandbox a11y

PY ?= $(CURDIR)/backend/.venv/bin/python3
RUN_DIR ?= runs/$(shell date +%Y%m%d-%H%M%S)
# Hosts whose Docker cannot enforce no-new-privileges (e.g. snap Docker) must opt out explicitly;
# the opt-out is recorded in every verification report. Leave unset elsewhere.
export LAZARUS_SANDBOX_ALLOW_NO_NNP ?=

# --- development -----------------------------------------------------------
dev:                      ## backend with reload (frontend: make frontend)
	cd backend && $(PY) -m uvicorn lazarus.main:app --reload --port 8000

frontend:                 ## build the UI into backend/static
	cd frontend && npm ci && npm run typecheck && npm run build

engine-images:            ## build the pinned modern verification runtime image (needs internet once)
	docker build -t lazarus-modern-runtime:2 backend/lazarus/engine/images/modern-runtime

a11y:                     ## axe-core WCAG audit of a running server: make a11y BASE=http://localhost:8000 JOBS="<job-id> ..."
	cd frontend && node scripts/a11y-audit.mjs $(BASE) $(JOBS)

clean-sandbox:            ## remove verification containers/networks left by a killed run
	-docker ps -a --filter label=lazarus.engine=1 -q | xargs -r docker rm -f
	-docker network ls --filter label=lazarus.engine=1 -q | xargs -r docker network rm

# --- tests -----------------------------------------------------------------
test-fast:                ## unit + API tests, no Docker (what the Differential Guardian hook runs)
	cd backend && $(PY) -m pytest tests -q -m "not integration and not deep and not fuzz"

test-engine:              ## Docker-backed sandbox tests (~1.5 min)
	cd backend && $(PY) -m pytest tests/test_engine_sandbox.py -q -m integration --timeout=600

test-e2e:                 ## full LIVE pipeline with a scripted AI, Postgres + both runtimes (~10 min)
	cd backend && $(PY) -m pytest tests/test_e2e_pipeline.py -q -m integration --timeout=900

test-appcheck:            ## sandboxed checks of a synthesized app: compile, import, Alembic, HTTP tests (~3 min)
	cd backend && $(PY) -m pytest tests/test_appcheck.py -q -m "integration or not integration" --timeout=600
test: test-fast test-engine test-appcheck test-e2e

fixtures:                 ## static autopsy of every curated fixture, with expected findings
	cd backend && $(PY) -W ignore -m lazarus.pipeline.check_fixtures

# --- engine without AI -----------------------------------------------------
verify-benchmark:         ## correct reference app: expect 0 unexpected divergences
	cd backend && $(PY) -W ignore -m lazarus.engine verify --target inventory-orders --out $(CURDIR)/$(RUN_DIR)/benchmark

verify-demo:              ## Controlled Demonstration - Seeded Defect: detect, minimize, repair
	cd backend && $(PY) -W ignore -m lazarus.engine verify --target inventory-orders-defective --out $(CURDIR)/$(RUN_DIR)/demo

export-replay:            ## re-record the replays/ used by the public demo (runs Docker; ~6 min)
	cd backend && JOBS_ROOT=$${JOBS_ROOT:-/tmp/lazarus-replay-jobs} $(PY) -W ignore -m lazarus.pipeline.replay export

# --- deployment ------------------------------------------------------------
demo:                     ## SAFE public demo: replay only, no Docker socket, no AI key
	docker compose up --build

up-local:                 ## full local mode with live/deterministic verification (mounts the Docker socket)
	mkdir -p $${LAZARUS_SCRATCH:-/tmp/lazarus-sandbox}
	docker compose -f docker-compose.yml -f docker-compose.exec.yml up --build
