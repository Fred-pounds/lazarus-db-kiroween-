
---
inclusion: always
---

# Independent Behavioral Verification Protocol

## Verification Philosophy

Generated code is untrusted until independently tested.

Passing a finite test suite provides empirical evidence,
not universal mathematical proof of equivalence.

## Baseline Integrity

- Prefer executing the original legacy implementation.
- Use a pinned isolated legacy runtime.
- Preserve the original source and record its hash.
- Do not let the synthesis or repair agent alter the baseline.
- Mark translated or simulated baselines explicitly.
- Report unsupported execution paths as inconclusive.

## Differential Testing

For each supported operation:

1. Construct equivalent initial database states.
2. Generate valid and invalid inputs.
3. Execute the original implementation.
4. Execute the modern implementation.
5. Normalize only explicitly approved representation differences.
6. Compare outputs and resulting database states.
7. Record and minimize unexpected counterexamples.

## Test Categories

- Known business scenarios
- Boundary value analysis
- Property-based generated inputs
- Invalid input handling
- Numeric precision and rounding
- Python 2 integer division semantics
- Database null handling
- Duplicate records
- Transaction consistency
- State transition sequences
- Security regression cases

## Test Budgets

Quick verification:
Target 100 generated examples per supported operation.

Deep verification:
Target 1,000 generated examples per supported operation,
subject to execution time and resource limits.

Report actual executed examples rather than requested counts.

## Independence

- The verifier must not depend on LLM judgments to determine
  whether deterministic outputs match.
- Generated tests must be supplemented by independently
  authored invariants and baseline-derived test strategies.
- Preserve a separate final evaluation seed or test set.
- Do not expose all final evaluation cases to the repair agent.

## Repair Constraints

- Preserve every discovered counterexample.
- Do not remove failing tests.
- Do not change expected outputs without documented approval.
- Reject patches that introduce regression failures.
- Limit repair attempts and execution time.

## Metrics

Report:

- Actual examples executed
- Valid-input behavioral agreement
- Unexpected divergence count
- Intentional behavior change count
- Security regression results
- Business rule coverage
- Repair attempts and successful repairs
- Unverified operations
- Verification runtime

Never report 100% equivalence when unsupported behavior,
unresolved failures or incomplete coverage remain.
