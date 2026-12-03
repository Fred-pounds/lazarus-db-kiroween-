
---
inclusion: always
---

# Lazarus DB — Product Vision

## Mission

Lazarus DB is an autonomous software resurrection engine
that recovers undocumented business knowledge from obsolete
software and transforms it into modern, secure, maintainable
applications with independently measured behavioral preservation.

## Core Problem

Legacy modernization is not primarily a code generation
problem. It is a knowledge recovery and verification problem.

AI-generated migrations can silently alter critical business
rules even when the resulting code compiles and appears correct.

## Product Differentiators

1. Source-grounded business rule archaeology.
2. Reverse-engineered, Kiro-compatible specifications.
3. Modern application and database schema synthesis.
4. Independent differential and property-based testing.
5. Counterexample-driven autonomous repair.
6. Auditable resurrection evidence.

## Target Users

- Software engineers maintaining legacy systems.
- Engineering teams migrating obsolete applications.
- Organizations with undocumented business-critical software.
- Developers auditing AI-generated code migrations.

## Hackathon Scope

Prioritize one complete and credible end-to-end resurrection
over broad but superficial language support.

Primary supported migration:
Python 2 + SQLite to Python 3 + FastAPI + PostgreSQL.

Secondary demonstrations:
- Vulnerable legacy authentication handlers.
- Legacy SQL reporting and order processing.

## Non-Goals

- Universal programming language translation.
- Unrestricted autonomous execution of arbitrary repositories.
- Claims of universal mathematical equivalence.
- Unsupported claims of production readiness.
- A chatbot that merely returns modernized code.

## Definition of Success

A user can submit a supported legacy application, inspect
its recovered business rules, generate a modern application,
observe independent verification, inspect discrepancies,
observe bounded repair attempts, and download a runnable
application with specifications and verification evidence.
