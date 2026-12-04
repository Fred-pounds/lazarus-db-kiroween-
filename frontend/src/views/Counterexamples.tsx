import { useParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { DivergenceRecord, StepResult } from "../api/types";
import { Badge, Card, CopyButton, EmptyState, Loading, Mono, PageHeader, Pre, Unavailable } from "../components/ui";
import { pretty } from "../lib";

const FIELDS: (keyof StepResult)[] = ["return_value", "exception_type", "exception_message", "timed_out", "db_state"];

class PyLiteral { constructor(readonly text: string) {} }

function toPy(v: unknown, indent = 0): string {
  if (v instanceof PyLiteral) return v.text;
  const pad = "    ".repeat(indent + 1);
  const end = "    ".repeat(indent);
  if (v === null || v === undefined) return "None";
  if (typeof v === "boolean") return v ? "True" : "False";
  if (typeof v === "number") return String(v);
  if (typeof v === "string") return JSON.stringify(v);
  if (Array.isArray(v)) return v.length === 0 ? "[]" : `[\n${v.map((x) => pad + toPy(x, indent + 1)).join(",\n")},\n${end}]`;
  const entries = Object.entries(v as Record<string, unknown>);
  return entries.length === 0 ? "{}" : `{\n${entries.map(([k, x]) => `${pad}${JSON.stringify(k)}: ${toPy(x, indent + 1)}`).join(",\n")},\n${end}}`;
}

export function pytestSnippet(d: DivergenceRecord): string {
  const steps = d.minimized_case.steps.map((s) => ({ op: s.op, args: s.args }));
  const expected = d.legacy_result.steps.map((s) => ({
    return_value: s.return_value_repr !== undefined ? new PyLiteral(s.return_value_repr) : s.return_value ?? null,
    exception_type: s.exception_type ?? null,
    exception_message: s.exception_message ?? null,
  }));
  return `import pytest

# Minimized counterexample ${d.minimized_case.case_id} for operation "${d.target_op}"${d.associated_rule_id ? ` (rule ${d.associated_rule_id})` : ""}.
# \`expected\` is the legacy (Python 2) baseline result; the modern implementation must reproduce it.
@pytest.mark.parametrize(
    "steps, expected",
    [
        (
            ${toPy(steps, 3)},
            ${toPy(expected, 3)},
        ),
    ],
)
def test_${d.target_op.replace(/\W/g, "_")}_matches_legacy(steps, expected, modern_runner):
    # \`modern_runner\` must execute the steps against a fresh database and return one result per step.
    results = modern_runner(steps)
    for got, want in zip(results, expected):
        assert got["return_value"] == want["return_value"]
        assert got["exception_type"] == want["exception_type"]
`;
}

function Side({ title, step, other }: { title: string; step: StepResult; other: StepResult }) {
  return (
    <div className="min-w-0">
      <p className="mb-1 text-xs font-medium text-muted">{title}</p>
      <div className="space-y-1">
        {FIELDS.map((f) => {
          const typed = f === "return_value" && step.return_value_repr !== undefined && other.return_value_repr !== undefined;
          const differs = typed ? step.return_value_repr !== other.return_value_repr
            : JSON.stringify(step[f] ?? null) !== JSON.stringify(other[f] ?? null);
          return (
            <div key={f} className={`rounded border p-1.5 ${differs ? "border-crimson/60 bg-crimson/10" : "border-border"}`}>
              <p className={`font-mono text-[11px] ${differs ? "text-crimson-text" : "text-muted"}`}>{f}{differs ? "  (differs)" : ""}</p>
              <pre tabIndex={0} className="overflow-x-auto font-mono text-xs">{typed ? step.return_value_repr : pretty(step[f] ?? null)}</pre>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function Counterexamples() {
  const { id = "" } = useParams();
  const r = useApi<DivergenceRecord[]>(`/jobs/${id}/counterexamples`);

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Counterexample Inspector"
        subtitle="Minimized inputs on which the modern implementation diverged from the legacy baseline. Each is preserved as a regression case." />
      {r.loading ? <Loading /> : r.error ? (
        <Unavailable error={r.error} what="Counterexamples" onRetry={r.refetch} hint="Verification not performed for this job." />
      ) : r.data && r.data.length === 0 ? (
        <EmptyState title="No counterexamples recorded">Verification produced no unexpected divergences within the tested scope. This does not prove equivalence.</EmptyState>
      ) : (
        <ul className="space-y-5">
          {(r.data ?? []).map((d) => (
            <li key={d.regression_file + d.minimized_case.case_id}>
              <Card title={<span className="flex flex-wrap items-center gap-2"><Mono>{d.target_op}</Mono>
                <Badge tone="crimson">{d.verdict.classification?.replace(/_/g, " ").toLowerCase() ?? "divergence"}</Badge>
                {d.associated_rule_id && <Badge mono>{d.associated_rule_id}</Badge>}</span>}
                actions={<CopyButton text={pytestSnippet(d)} label="Copy as pytest parametrize" />}>
                <dl className="mb-3 grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
                  <div><dt className="text-xs text-muted">Occurrences</dt><dd className="font-mono">{d.occurrences}</dd></div>
                  <div><dt className="text-xs text-muted">Minimization rounds</dt><dd className="font-mono">{d.minimization_rounds}</dd></div>
                  <div><dt className="text-xs text-muted">Original steps → minimized</dt><dd className="font-mono">{d.original_case.steps.length} → {d.minimized_case.steps.length}</dd></div>
                  <div><dt className="text-xs text-muted">Regression file</dt><dd className="break-all font-mono text-xs">{d.regression_file}</dd></div>
                </dl>
                {d.verdict.reason && <p className="mb-3 rounded border border-border bg-obsidian p-2 text-sm">{d.verdict.reason}</p>}
                {d.verdict.diffs.length > 0 && (
                  <p className="mb-3 text-xs text-muted">Differing: {d.verdict.diffs.map((x) => `step ${x.step_index} ${x.op} [${x.fields.join(", ")}]`).join("; ")}</p>
                )}
                <div className="grid gap-4 lg:grid-cols-2">
                  <Side title="Legacy result (failing step)" step={d.legacy_step} other={d.modern_step} />
                  <Side title="Modern result (failing step)" step={d.modern_step} other={d.legacy_step} />
                </div>
                <div className="mt-4 grid gap-4 lg:grid-cols-2">
                  <details><summary className="cursor-pointer text-xs text-muted">Minimized case <Mono>{d.minimized_case.case_id}</Mono> ({d.minimized_case.steps.length} steps)</summary>
                    <Pre className="mt-2">{pretty(d.minimized_case.steps)}</Pre></details>
                  <details><summary className="cursor-pointer text-xs text-muted">Original case <Mono>{d.original_case.case_id}</Mono> ({d.original_case.steps.length} steps)</summary>
                    <Pre className="mt-2">{pretty(d.original_case.steps)}</Pre></details>
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
