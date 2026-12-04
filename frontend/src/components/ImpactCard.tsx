import type { TestCaseRecord, VerificationReport } from "../api/types";
import { Badge, Card, Mono } from "./ui";

// Plain-language summary of what the modern port changed, before and after repair: the "so what" of a run.
const PRIORITY = ["known", "security", "rounding", "integer_division", "boundary", "error", "state", "stateful", "property"];
const printable = (s: string) => /^[\x20-\x7e]*$/.test(s);

function lastStep(c: TestCaseRecord) {
  const steps = (c.input_data.steps as { op: string; args: Record<string, unknown> }[] | undefined) ?? [];
  return [...steps].reverse().find((s) => s.op === c.operation) ?? steps[steps.length - 1];
}
function call(c: TestCaseRecord) {
  const s = lastStep(c);
  if (!s) return c.operation + "(…)";
  const args = Object.entries(s.args ?? {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(", ");
  return `${s.op}(${args})`;
}
const result = (r: TestCaseRecord["legacy_result"]) => r.exception_type ? r.exception_type : JSON.stringify(r.return_value ?? null);

function example(cases: TestCaseRecord[]) {
  const rank = (c: TestCaseRecord) => {
    const cat = String(c.input_data.category ?? "");
    const p = PRIORITY.indexOf(cat);
    const text = call(c);
    const n = ((c.input_data.steps as unknown[] | undefined) ?? []).length;
    return (printable(text) ? 0 : 1e6) + (n > 1 ? 1e5 : 0) + (p < 0 ? PRIORITY.length : p) * 1e3 + text.length;
  };
  return [...cases].sort((a, b) => rank(a) - rank(b))[0];
}

const changed = (r: VerificationReport) => {
  const by: Record<string, TestCaseRecord[]> = {};
  for (const c of r.test_cases) if (c.classification === "UNEXPECTED_DIVERGENCE") (by[c.operation] ??= []).push(c);
  return by;
};

export function ImpactCard({ initial, final }: { initial: VerificationReport; final: VerificationReport }) {
  const before = changed(initial), after = changed(final);
  const ops = Object.keys(before).sort((a, b) => before[b].length - before[a].length);
  const total = initial.unexpected_divergences, left = final.unexpected_divergences;
  const fixed = Math.max(0, total - left);
  const same = initial.operations_tested.filter((o) => !before[o]).length;
  const cases = initial.examples_per_operation ?? {};

  return (
    <Card title="What the modern port changed" className="mb-5">
      {total === 0 ? (
        <p className="text-lg">No behaviour changes found: the modern app agreed with the original in every tested case.</p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-8 gap-y-2" data-impact="headline">
            <p data-impact="changed"><span className="font-mono text-3xl font-semibold text-crimson-text">{total}</span>{" "}
              <span className="text-muted">of {initial.total_examples} behaviours changed by the port</span></p>
            <p><span className="font-mono text-3xl font-semibold text-emerald-text">{fixed}</span>{" "}
              <span className="text-muted">repaired and re-verified</span></p>
            <p><span className={`font-mono text-3xl font-semibold ${left ? "text-amber-text" : "text-emerald-text"}`}>{left}</span>{" "}
              <span className="text-muted">{left ? "still differ: flagged for a human" : "still differ"}</span></p>
          </div>
          <table className="mt-4 w-full text-sm" data-impact="table">
            <thead><tr className="text-left text-xs uppercase tracking-wide text-muted">
              <th className="py-2 pr-3 font-medium">Operation</th><th className="py-2 pr-3 font-medium">Changed</th>
              <th className="py-2 pr-3 font-medium">Example</th><th className="py-2 pr-3 font-medium">Original</th>
              <th className="py-2 pr-3 font-medium">Port</th><th className="py-2 font-medium">Now</th></tr></thead>
            <tbody className="divide-y divide-border">
              {ops.map((op) => {
                const still = after[op]?.length ?? 0;
                const ex = example(still ? after[op] : before[op]);
                return (
                  <tr key={op} data-op={op}>
                    <td className="py-2 pr-3"><Mono>{op}</Mono></td>
                    <td className="py-2 pr-3 font-mono whitespace-nowrap">{before[op].length}{cases[op] ? ` / ${cases[op]}` : ""}</td>
                    <td className="max-w-[22rem] truncate py-2 pr-3"><Mono className="text-muted">{call(ex)}</Mono></td>
                    <td className="py-2 pr-3"><Mono className="text-emerald-text">{result(ex.legacy_result)}</Mono></td>
                    <td className="py-2 pr-3"><Mono className="text-crimson-text">{result(ex.modern_result)}</Mono></td>
                    <td className="py-2">{still
                      ? <Badge tone="amber">still differs ({still})</Badge>
                      : <Badge tone="emerald">repaired</Badge>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {same > 0 && <p className="mt-3 text-xs text-muted">{same} other operations behaved identically in every tested case.</p>}
        </>
      )}
    </Card>
  );
}
