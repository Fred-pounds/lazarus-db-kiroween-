
---
inclusion: always
---

# Architecture and Pipeline Contracts

## Stage 1: Static Autopsy

Produce an AutopsyReport containing:

- Source files and detected language versions
- Dependency inventory
- Database schema inventory
- Entry points
- Vulnerability findings
- Severity and confidence
- Source file and line references
- Unsupported constructs and analysis limitations

Do not execute code during static analysis.

## Stage 2: Software DNA Extraction

Produce a SoftwareDNA artifact containing:

- BusinessRule objects with stable IDs
- Inputs and outputs
- Preconditions and postconditions
- Database entities and relationships
- State transitions
- Business invariants
- Boundary conditions
- Error behavior
- Source evidence
- Confidence and unresolved ambiguities

Every inferred rule must reference source evidence.

Do not silently invent missing requirements.

## Stage 3: Specification Reconstruction

Generate:

- requirements.md using EARS notation
- design.md
- tasks.md
- traceability.json

Link requirements to business rules and source evidence.

Generated specifications must be compatible with Kiro's
spec-driven development workflow.

Distinguish inferred requirements from confirmed requirements.

## Stage 4: Modern Application Synthesis

Generate:

- Typed FastAPI endpoints
- Pydantic request and response schemas
- SQLAlchemy models
- Parameterized database operations
- PostgreSQL migrations
- Legacy data migration scripts
- Dependency declarations
- Tests and setup documentation

Preserve supported legitimate business behavior.

Document intentional changes, including security fixes.

## Stage 5: Independent Verification

Execute supported legacy and modern implementations against
equivalent initial database states and generated inputs.

Compare:

- Return values
- Response semantics
- Exceptions and error behavior
- Database mutations
- Transaction outcomes
- Business invariants

Classify differences as:

- Unexpected behavioral divergence
- Intentional security improvement
- Approved modernization change
- Unsupported or inconclusive behavior

Produce reproducible counterexamples.

## Stage 6: Autonomous Repair and Certification

For unexpected divergences:

1. Preserve the failing input as a regression test.
2. Identify the associated requirement and source evidence.
3. Diagnose the likely root cause.
4. Generate a minimal targeted patch.
5. Rerun the failing test.
6. Rerun the complete regression suite.
7. Repeat for at most three repair attempts by default.

Never modify the independent baseline to make tests pass.

Never weaken tests to hide behavioral divergence.

Generate a ResurrectionReport with:

- Source and generated artifact hashes
- Recovered requirements
- Verification scope
- Test counts and observed agreement
- Security findings and tested remediations
- Repair history
- Unresolved discrepancies
- Known limitations
- Exportable application artifacts

## Pipeline States

QUEUED
AUTOPSY
EXTRACTING_DNA
RECONSTRUCTING_SPECS
SYNTHESIZING
VERIFYING
REPAIRING
VERIFIED
PARTIALLY_VERIFIED
FAILED

Persist structured stage results.

Emit progress events based on actual completed operations,
not artificial timers.
