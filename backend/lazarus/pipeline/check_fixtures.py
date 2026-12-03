"""`make fixtures`: static autopsy of each curated fixture against its documented findings."""
from __future__ import annotations

import sys

from lazarus.pipeline.autopsy import AutopsyAnalyzer
from lazarus.pipeline.ingestion import SampleLoader

EXPECTED = {   # sample -> (minimum tables, finding categories that must be present)
    "inventory-orders": (3, {"SQL_INJECTION"}),
    "legacy-auth": (1, {"SQL_INJECTION", "INSECURE_HASH", "HARDCODED_CREDENTIAL"}),
    "order-reporting": (0, {"SQL_INJECTION"}),
}


def main() -> int:
    failures = 0
    for sample, (min_tables, categories) in EXPECTED.items():
        report = AutopsyAnalyzer().analyze(SampleLoader().load(sample, "fixture-check"))
        found = {f.category for f in report.vulnerability_findings}
        problems = []
        if len(report.schema_items) < min_tables:
            problems.append("expected >= %d tables, found %d" % (min_tables, len(report.schema_items)))
        if not categories <= found:
            problems.append("missing finding categories %s" % sorted(categories - found))
        print("%-18s %s  tables=%d findings=%s" % (sample, "FAIL" if problems else "ok  ",
                                                  len(report.schema_items), sorted(found)))
        for p in problems:
            print("    - " + p)
        failures += bool(problems)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
