#!/usr/bin/env bash
# Differential Guardian: run fast unit + differential regression tests after an
# engine/ Python file is saved. Read-only: never edits baselines, expected
# outputs, regression cases or tests. Skips integration, deep and fuzz tests.
set -uo pipefail
[ "${LAZARUS_HOOK:-}" = "differential-guardian" ] && exit 0   # recursion guard
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT/backend" || { echo "DIFFERENTIAL_GUARDIAN: backend/ not found"; exit 0; }
PY=".venv/bin/python3"; [ -x "$PY" ] || PY="python3"
out="$(LAZARUS_HOOK=differential-guardian PYTHONDONTWRITEBYTECODE=1 timeout 55 \
  "$PY" -m pytest tests -x -q -p no:cacheprovider --timeout=30 \
  -m "not integration and not deep and not fuzz" 2>&1)"
code=$?
printf '%s\n' "$out" | tail -40
if [ "$code" -eq 0 ]; then
  echo "DIFFERENTIAL_GUARDIAN: PASS"
else
  echo "DIFFERENTIAL_GUARDIAN: FAIL (pytest exit $code). Fix the implementation. Do not edit the legacy baseline, expected outputs, regression cases or existing tests to make this pass."
fi
exit 0
