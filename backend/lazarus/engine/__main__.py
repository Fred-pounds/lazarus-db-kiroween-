"""Command-line entry point for the verification engine.

    python -m lazarus.engine verify --target inventory-orders-defective --out ./runs/demo

Runs Stages 5 and 6 only, with the deterministic rule-based proposer by
default (no AI, no API key). Use --proposer ai to use the configured provider.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from lazarus.engine.proposers import AIPatchProposer, DivisionRuleProposer
from lazarus.engine.runner import SandboxError
from lazarus.engine.stage import run_engine, summary_line
from lazarus.engine.targets import TARGETS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lazarus.engine")
    sub = parser.add_subparsers(dest="command", required=True)
    v = sub.add_parser("verify", help="differentially verify (and repair) an approved target")
    v.add_argument("--target", required=True, choices=sorted(TARGETS))
    v.add_argument("--out", required=True, help="new, empty directory for artifacts")
    v.add_argument("--mode", choices=["quick", "deep"], default="quick")
    v.add_argument("--seed", type=int, default=20251031)
    v.add_argument("--per-operation", type=int, default=None)
    v.add_argument("--max-attempts", type=int, default=3)
    v.add_argument("--proposer", choices=["rule", "ai"], default="rule")
    args = parser.parse_args(argv)

    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        parser.error("--out must be a new or empty directory (baselines are write-once)")
    out.mkdir(parents=True, exist_ok=True)
    if args.proposer == "ai":
        from lazarus.ai.base import build_provider
        from lazarus.config import settings
        proposer = AIPatchProposer(build_provider(settings.ai_provider, settings.ai_api_key, settings.ai_model))
    else:
        proposer = DivisionRuleProposer()

    target = TARGETS[args.target]
    if target.is_controlled_demonstration:
        print("NOTE: %s" % target.label)
    started = time.monotonic()

    def emit(phase: str, message: str, done: int, total: int | None) -> None:
        progress = " [%d/%d]" % (done, total) if total else ""
        print("%7.1fs %-10s %s%s" % (time.monotonic() - started, phase, message, progress), flush=True)

    try:
        result = run_engine(target, out, mode=args.mode, seed=args.seed, per_operation=args.per_operation,
                            proposer=proposer, max_attempts=args.max_attempts, emit=emit)
    except SandboxError as exc:
        print("sandbox unavailable: %s" % exc, file=sys.stderr)
        return 2
    print(summary_line(result))
    for reason in result.state_reasons:
        print("  - %s" % reason)
    print("artifacts: %s" % out)
    return 0 if result.final_state == "VERIFIED" else 1


if __name__ == "__main__":
    sys.exit(main())
