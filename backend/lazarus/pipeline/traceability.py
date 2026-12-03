"""Deterministic traceability links: rule -> implementation files, rule -> verification status.

Both are derived from recorded facts (source evidence paths, executed test results),
never from model opinion.
"""
from __future__ import annotations

from pathlib import PurePosixPath
from typing import Callable, Optional

from lazarus.models.dna import SoftwareDNA, VerificationStatus
from lazarus.models.specs import TraceabilityMap
from lazarus.models.synthesis import GeneratedFile
from lazarus.models.verification import VerificationReport


def link_implementations(tmap: TraceabilityMap, dna: SoftwareDNA, files: list[GeneratedFile]) -> TraceabilityMap:
    """Point each rule at the generated module that ports the legacy file holding its evidence.

    legacy `pricing.py` evidence -> generated `app/core/pricing.py`. If a rule has no such
    module (for example no contract layer was generated), fall back to generated files that
    declare the rule in their own `rule_ids`."""
    paths = {f.path for f in files}
    updated = tmap.model_copy(deep=True)
    for rule in dna.business_rules:
        link = updated.links.get(rule.rule_id)
        if link is None:
            continue
        found: list[str] = []
        for ev in rule.source_evidence:
            candidate = "app/core/%s.py" % PurePosixPath(ev.file_path).stem
            if candidate in paths and candidate not in found:
                found.append(candidate)
        if not found:
            found = sorted(f.path for f in files if rule.rule_id in f.rule_ids and f.file_type != "test")[:5]
        link.implementation_paths = found
    return updated


def rule_statuses(dna: SoftwareDNA, report: VerificationReport,
                  rule_for_op: Callable[[str], Optional[str]]) -> dict[str, VerificationStatus]:
    """Status per rule from executed results.

    VERIFIED means every executed case touching the rule's operations agreed (or differed only
    by an approved change). It is evidence within the tested scope, not proof."""
    results = report.operation_results
    by_rule: dict[str, list[dict[str, int]]] = {}
    for op, tally in results.items():
        rid = rule_for_op(op)
        if rid:
            by_rule.setdefault(rid, []).append(tally)
    out: dict[str, VerificationStatus] = {}
    for rule in dna.business_rules:
        tallies = by_rule.get(rule.rule_id, [])
        if not tallies:
            out[rule.rule_id] = VerificationStatus.PENDING          # no executed case exercised it
        elif sum(t["unexpected"] for t in tallies):
            out[rule.rule_id] = VerificationStatus.DIVERGENT
        elif sum(t["agreed"] for t in tallies) == 0:
            out[rule.rule_id] = VerificationStatus.INCONCLUSIVE
        else:
            out[rule.rule_id] = VerificationStatus.VERIFIED
    return out


def apply_statuses(dna: SoftwareDNA, statuses: dict[str, VerificationStatus]) -> SoftwareDNA:
    updated = dna.model_copy(deep=True)
    for rule in updated.business_rules:
        rule.verification_status = statuses.get(rule.rule_id, rule.verification_status)
    return updated
