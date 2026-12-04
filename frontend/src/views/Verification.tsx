import { useState } from "react";
import { useParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import { usePipelineEvents } from "../hooks/usePipelineEvents";
import { useAppCtx } from "../components/useAppCtx";
import { TERMINAL_STAGES, type TestCaseRecord, type VerificationReport, type VerificationView } from "../api/types";
import { Badge, Card, EmptyState, Loading, Mono, PageHeader, Pre, td, th, Unavailable, type Tone } from "../components/ui";
import { Histogram, StatBar } from "../components/StatBar";
import { ImpactCard } from "../components/ImpactCard";
import { fmtDuration, pretty } from "../lib";

const QUICK_TARGET = 100;
const clsTone: Record<string, Tone> = {
  UNEXPECTED_DIVERGENCE: "crimson", INTENTIONAL_SECURITY_IMPROVEMENT: "amber", APPROVED_MODERNIZATION: "neutral", INCONCLUSIVE: "amber",
};

function ReportPanel({ r }: { r: VerificationReport }) {
  const opsBelow = (op: string) => r.mode === "quick" && (r.examples_per_operation?.[op] ?? 0) < QUICK_TARGET;
  const ex = r.examples_per_operation ?? {};
  const disagreed = r.test_cases.filter((c) => c.classification !== null);
  return (
    <div className="space-y-5">
      <Card title="Agreement within tested scope">
        <p className="text-2xl font-semibold">
          <span className="font-mono">{r.agreed}/{r.total_examples}</span>{" "}
          <span className="text-base font-normal text-muted">cases agreed within tested scope</span>
        </p>
        <div className="mt-3">
          <StatBar ariaLabel="Case outcomes"
            segments={[
              { label: "Agreed", value: r.agreed, color: "#10b981" },
              { label: "Unexpected divergence", value: r.unexpected_divergences, color: "#dc2626" },
              { label: "Intentional security change", value: r.intentional_improvements, color: "#f59e0b" },
              { label: "Approved modernization", value: r.approved_modernizations, color: "#7c3aed" },
              { label: "Inconclusive", value: r.inconclusive, color: "#6b7280" },
            ]} />
        </div>
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 text-sm md:grid-cols-4">
          <Fact k="Mode" v={r.mode} />
          <Fact k="Random seed" v={String(r.random_seed)} mono />
          <Fact k="Runtime" v={fmtDuration(r.runtime_seconds * 1000)} />
          <Fact k="Total steps" v={r.total_steps != null ? String(r.total_steps) : "not reported"} />
          <Fact k="Budget exhausted" v={r.budget_exhausted ? "yes: planned cases were not all run" : "no"} warn={r.budget_exhausted} />
          <Fact k="Modern target" v={r.modern_target || "not reported"} />
          <Fact k="Baseline hash" v={r.baseline_hash} mono />
        </dl>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Input categories">
          {r.input_categories && Object.keys(r.input_categories).length > 0
            ? <Histogram data={r.input_categories} /> : <p className="text-sm text-muted">Not reported.</p>}
        </Card>
        <Card title="Operations">
          <p className="text-xs text-muted">Tested: <Mono className="text-ink">{r.operations_tested.join(", ") || "none"}</Mono></p>
          <p className="mt-1 text-xs text-muted">Untested: {r.operations_untested.length === 0 ? "none" :
            <Mono className="text-amber-text">{r.operations_untested.join(", ")}</Mono>}</p>
          {Object.keys(ex).length > 0 ? (
            <table className="mt-3 w-full">
              <thead><tr><th className={th}>Operation</th><th className={`${th} text-right`}>Examples</th><th className={th}></th></tr></thead>
              <tbody className="divide-y divide-border">
                {Object.entries(ex).sort((a, b) => a[0].localeCompare(b[0])).map(([op, n]) => (
                  <tr key={op}>
                    <td className={`${td} font-mono text-xs`}>{op}</td>
                    <td className={`${td} text-right font-mono text-xs`}>{n}</td>
                    <td className={td}>{opsBelow(op) && <Badge tone="amber" title={`Quick mode targets ${QUICK_TARGET} examples per operation`}>below target</Badge>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <p className="mt-3 text-sm text-muted">Examples per operation not reported.</p>}
        </Card>
      </div>

      {(r.scope_notes?.length ?? 0) > 0 && (
        <Card title="Scope notes"><ul className="list-disc space-y-1 pl-5 text-sm">{r.scope_notes!.map((n, i) => <li key={i}>{n}</li>)}</ul></Card>
      )}
      {r.environment && Object.keys(r.environment).length > 0 && (
        <Card title="Execution environment">
          <dl className="grid gap-x-6 gap-y-1 text-xs md:grid-cols-2">
            {Object.entries(r.environment).map(([k, v]) => (
              <div key={k} className="flex gap-2"><dt className="shrink-0 font-mono text-muted">{k}</dt><dd className="break-words font-mono">{v}</dd></div>
            ))}
          </dl>
        </Card>
      )}

      <Card title={`Cases that did not agree (${disagreed.length})`}>
        {disagreed.length === 0 ? (
          <p className="text-sm text-muted">
            {r.test_cases.length === 0
              ? "This report carries no per-case records."
              : "No non-agreeing cases in this report."}
          </p>
        ) : <CaseList cases={disagreed} />}
      </Card>
    </div>
  );
}

function Fact({ k, v, mono, warn }: { k: string; v: string; mono?: boolean; warn?: boolean }) {
  return (
    <div className="min-w-0"><dt className="text-xs text-muted">{k}</dt>
      <dd className={`break-words ${mono ? "font-mono text-xs" : ""} ${warn ? "text-amber-text" : ""}`}>{v}</dd></div>
  );
}

const outcome = (x: TestCaseRecord["legacy_result"]) =>
  x.exception_type ? `${x.exception_type}: ${x.exception_message ?? ""}` : pretty(x.return_value);

function CaseList({ cases }: { cases: TestCaseRecord[] }) {
  const LIMIT = 100;
  return (
    <>
      {cases.length > LIMIT && <p className="mb-2 text-xs text-muted">Showing the first {LIMIT} of {cases.length}.</p>}
      <ul className="space-y-2">
        {cases.slice(0, LIMIT).map((c) => (
          <li key={c.test_id}>
            <details className="rounded border border-border">
              <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2 text-sm">
                <Mono>{c.test_id}</Mono><Mono className="text-muted">{c.operation}</Mono>
                {c.classification && <Badge tone={clsTone[c.classification]}>{c.classification.replace(/_/g, " ").toLowerCase()}</Badge>}
                {c.associated_rule_id && <Badge mono>{c.associated_rule_id}</Badge>}
              </summary>
              <div className="space-y-3 border-t border-border p-3">
                {c.reason && <p className="text-sm">{c.reason}</p>}
                <div><p className="mb-1 text-xs text-muted">Input (steps)</p><Pre>{pretty(c.input_data)}</Pre></div>
                <div className="grid gap-3 md:grid-cols-2">
                  <div><p className="mb-1 text-xs text-muted">Legacy (Python 2)</p><Pre>{outcome(c.legacy_result)}</Pre></div>
                  <div><p className="mb-1 text-xs text-muted">Modern</p><Pre>{outcome(c.modern_result)}</Pre></div>
                </div>
                {c.regression_file && <p className="text-xs text-muted">Regression file: <Mono className="text-ink">{c.regression_file}</Mono></p>}
              </div>
            </details>
          </li>
        ))}
      </ul>
    </>
  );
}

export function Verification() {
  const { id = "" } = useParams();
  const { job } = useAppCtx();
  const running = job != null && !TERMINAL_STAGES.includes(job.stage);
  const live = usePipelineEvents(running ? id : undefined);
  const v = useApi<VerificationView>(`/jobs/${id}/verification`);
  const [tab, setTab] = useState<"initial" | "final">("final");

  const liveStages = (["VERIFYING", "REPAIRING"] as const).map((s) => [s, live.stages[s]] as const).filter(([, x]) => x);

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Verification Console"
        subtitle="Differential testing of the pinned legacy baseline against the modern implementation. Agreement is reported only for the tested scope." />

      {running && (
        <Card title="Live progress (from pipeline events)" className="mb-5">
          {liveStages.length === 0 ? <p className="text-sm text-muted">Waiting for the verification stage to emit events.</p> : (
            <ul className="space-y-2 text-sm">{liveStages.map(([s, x]) => (
              <li key={s}><Mono className="text-violet-text">{s}</Mono> <Badge>{x!.status}</Badge>{" "}
                <span className="text-muted">{x!.message}</span>
                {x!.progress && <span className="ml-2 font-mono text-xs">{x!.progress.completed}{x!.progress.total ? `/${x!.progress.total}` : ""} {x!.progress.unit}</span>}
              </li>
            ))}</ul>
          )}
        </Card>
      )}

      {v.loading ? <Loading /> : v.error ? (
        <Unavailable error={v.error} what="Verification" onRetry={v.refetch}
          hint="Verification not performed for this job. Dynamic verification runs only for approved sample applications in sandboxed execution." />
      ) : v.data && (
        <>
          {v.data.is_controlled_demonstration && !job?.is_controlled_demonstration && (
            <div role="note" className="mb-4 rounded border border-amber/40 bg-amber/10 px-4 py-2 text-sm font-medium text-amber-text">
              Controlled Demonstration — Seeded Defect
            </div>
          )}
          {(() => {
            const npp = v.data.initial_report.environment?.no_new_privileges ?? v.data.final_report.environment?.no_new_privileges;
            return npp && npp.startsWith("NOT ENFORCED") ? (
              <div role="alert" className="mb-4 rounded border border-amber/40 bg-amber/10 px-4 py-2 text-sm text-amber-text">
                Sandbox hardening notice: <span className="font-mono">no_new_privileges = {npp}</span>
              </div>
            ) : null;
          })()}
          <Card className="mb-5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{v.data.label}</span>
              <Mono className="text-muted">{v.data.target_id}</Mono>
              <Badge tone={v.data.final_state === "VERIFIED" ? "emerald" : "amber"}>{v.data.final_state.replace("_", " ")}</Badge>
            </div>
            {v.data.state_reasons.length > 0 && (
              <ul className="mt-2 list-disc space-y-0.5 pl-5 text-sm text-muted">{v.data.state_reasons.map((s, i) => <li key={i}>{s}</li>)}</ul>
            )}
          </Card>

          <ImpactCard initial={v.data.initial_report} final={v.data.final_report} />

          <div role="tablist" aria-label="Verification pass" className="mb-4 flex gap-1 border-b border-border">
            {(["initial", "final"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t ? "border-violet text-ink" : "border-transparent text-muted hover:text-ink"}`}>
                {t === "initial" ? "Initial (before repair)" : "Final (after repair, if any)"}
              </button>
            ))}
          </div>
          <ReportPanel r={tab === "initial" ? v.data.initial_report : v.data.final_report} />

          <Card title="Independent invariants" className="mt-5">
            {v.data.invariants.length === 0 ? <p className="text-sm text-muted">No invariants were evaluated.</p> : (
              <div tabIndex={0} className="overflow-x-auto">
                <table className="w-full min-w-[40rem]">
                  <thead><tr><th className={th}>ID</th><th className={th}>Invariant</th><th className={`${th} text-right`}>Checked</th>
                    <th className={`${th} text-right`}>Legacy violations</th><th className={`${th} text-right`}>Modern violations</th></tr></thead>
                  <tbody className="divide-y divide-border">{v.data.invariants.map((i) => (
                    <tr key={i.invariant_id}>
                      <td className={`${td} font-mono text-xs`}>{i.invariant_id}</td>
                      <td className={td}>{i.description}</td>
                      <td className={`${td} text-right font-mono`}>{i.cases_checked}</td>
                      <td className={`${td} text-right font-mono ${i.legacy_violation_count ? "text-amber-text" : ""}`}>{i.legacy_violation_count}</td>
                      <td className={`${td} text-right font-mono ${i.modern_violation_count ? "text-crimson-text" : ""}`}>{i.modern_violation_count}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
            <p className="mt-2 text-xs text-muted">Violations in the legacy column are baseline findings, not modern regressions.</p>
          </Card>

          {Object.keys(v.data.artifact_hashes).length === 0 && <div className="mt-5"><EmptyState title="No artifact hashes recorded" /></div>}
        </>
      )}
    </div>
  );
}
