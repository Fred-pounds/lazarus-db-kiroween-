import { Link, useParams } from "react-router-dom";
import { Download } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { AppCheck, ResurrectionReport, StageRecord } from "../api/types";
import { Badge, Card, confTone, CopyButton, EmptyState, List, Loading, Mono, PageHeader, sevTone, td, th, Unavailable, verifTone } from "../components/ui";
import { ModeBadge } from "../components/ModeBadge";
import { fmtDate, pretty, sourceLink, STAGE_LABEL } from "../lib";

const btn = "inline-flex items-center gap-1.5 rounded-md border border-border bg-raised px-3 py-1.5 text-sm text-ink hover:border-violet-text";

const isArr = (v: unknown): v is unknown[] => Array.isArray(v);
const strs = (v: unknown): string[] => (isArr(v) ? v.map((x) => (typeof x === "string" ? x : pretty(x))) : []);

function CheckList({ checks, label }: { checks: AppCheck[]; label: string }) {
  return (
    <ul className="space-y-2" aria-label={label}>
      {checks.map((c) => (
        <li key={c.name} className="text-sm">
          <Badge tone={c.ok ? "emerald" : "crimson"}>{c.ok ? "PASS" : "FAIL"}</Badge> <span className="ml-1">{c.name}</span>
          {!c.ok && <pre tabIndex={0} className="mt-1 overflow-x-auto rounded bg-obsidian p-2 font-mono text-xs text-crimson-text">{c.detail}</pre>}
        </li>
      ))}
    </ul>
  );
}

export function Report() {
  const { id = "" } = useParams();
  const r = useApi<ResurrectionReport>(`/jobs/${id}/report`);
  const d = r.data;

  const downloads = (
    <div className="flex flex-wrap gap-2">
      <a className={btn} href={`/jobs/${id}/report`} download={`report-${id}.json`}><Download size={14} aria-hidden /> Download report (JSON)</a>
      <a className={btn} href={`/jobs/${id}/report.md`} download={`report-${id}.md`}><Download size={14} aria-hidden /> Download report (Markdown)</a>
      <a className={btn} href={`/jobs/${id}/export`} download={`resurrection-${id}.zip`}><Download size={14} aria-hidden /> Download resurrection ZIP</a>
    </div>
  );

  return (
    <div className="mx-auto max-w-5xl">
      <PageHeader title="Resurrection Report" subtitle="Auditable summary of what was recovered, generated and verified." right={downloads} />
      {r.loading ? <Loading /> : r.error ? (
        <Unavailable error={r.error} what="Report" onRetry={r.refetch} hint="The report is generated when the pipeline reaches a final state." />
      ) : d && (
        <div className="space-y-5">
          <Card title="Summary">
            <div className="flex flex-wrap items-center gap-2">
              <ModeBadge mode={String(d.execution_mode)} />
              {d.final_state && <Badge tone={d.final_state === "VERIFIED" ? "emerald" : d.final_state === "FAILED" ? "crimson" : "amber"}>{String(d.final_state).replace("_", " ")}</Badge>}
              {d.is_controlled_demonstration && <Badge tone="amber">Controlled Demonstration — Seeded Defect</Badge>}
            </div>
            <dl className="mt-3 grid gap-3 text-sm md:grid-cols-3">
              <div><dt className="text-xs text-muted">Job</dt><dd className="break-all font-mono text-xs">{d.job_id}</dd></div>
              <div><dt className="text-xs text-muted">Generated</dt><dd>{d.generated_at ? fmtDate(d.generated_at) : "not recorded"}</dd></div>
              <div><dt className="text-xs text-muted">Source hash</dt><dd className="break-all font-mono text-xs">{d.source_hash}</dd></div>
            </dl>
            {strs(d.state_reasons).length > 0 && <div className="mt-3"><p className="text-xs text-muted">State reasons</p><List items={strs(d.state_reasons)} /></div>}
            {strs(d.notes).length > 0 && <div className="mt-3"><p className="text-xs text-muted">Notes</p><List items={strs(d.notes)} /></div>}
          </Card>

          <Card title={`Business rules (${d.business_rules?.length ?? 0})`}>
            {!d.business_rules?.length ? <p className="text-sm text-muted">No business rules in this report (DNA extraction may not have been performed).</p> : (
              <div tabIndex={0} className="overflow-x-auto"><table className="w-full min-w-[40rem]">
                <thead><tr><th className={th}>ID</th><th className={th}>Name</th><th className={th}>Category</th><th className={th}>Confidence</th><th className={th}>Status</th></tr></thead>
                <tbody className="divide-y divide-border">{d.business_rules.map((b) => (
                  <tr key={b.rule_id}>
                    <td className={`${td} font-mono text-xs`}><Link className="text-violet-text underline" to={`/jobs/${id}/dna`}>{b.rule_id}</Link></td>
                    <td className={td}>{b.name}</td><td className={`${td} font-mono text-xs`}>{b.category}</td>
                    <td className={td}><Badge tone={confTone[b.confidence]}>{b.confidence}</Badge></td>
                    <td className={td}><Badge tone={verifTone[b.verification_status]}>{b.verification_status}</Badge></td>
                  </tr>))}</tbody>
              </table></div>
            )}
          </Card>

          <Card title={`Security findings (${d.security_findings?.length ?? 0}) and remediations (${d.security_remediations?.length ?? 0})`}>
            {!d.security_findings?.length ? <p className="text-sm text-muted">No security findings in this report.</p> : (
              <ul className="space-y-2">{d.security_findings.map((f) => (
                <li key={f.finding_id} className="rounded border border-border p-2 text-sm">
                  <div className="flex flex-wrap items-center gap-2"><Badge tone={sevTone[f.severity]}>{f.severity}</Badge>
                    <Mono>{f.category}</Mono>
                    <Link to={sourceLink(id, f.file_path, f.line_start)} className="font-mono text-xs text-violet-text underline">{f.file_path}:{f.line_start}</Link></div>
                  <p className="mt-1">{f.description}</p>
                </li>))}</ul>
            )}
            {d.security_remediations?.length > 0 && (
              <>
                <h3 className="mb-2 mt-4 text-xs font-medium uppercase text-muted">Remediations / intentional changes</h3>
                <ul className="space-y-2">{d.security_remediations.map((c, i) => (
                  <li key={i} className="rounded border border-border p-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={c.change_type === "INTENTIONAL_SECURITY_IMPROVEMENT" ? "amber" : "neutral"}>{c.change_type.replace(/_/g, " ").toLowerCase()}</Badge>
                      {c.rule_id && <Badge mono>{c.rule_id}</Badge>}
                    </div>
                    <p className="mt-1">{c.description}</p>
                    <p className="mt-1 text-xs text-muted">Rationale: {c.rationale}</p>
                  </li>))}</ul>
              </>
            )}
          </Card>

          <Card title="Verification summary">
            {!d.verification_summary ? <p className="text-sm text-muted">Verification not performed for this job.</p> : (
              <>
                {/* Backend-authored wording, displayed verbatim. */}
                <p className="text-sm">{d.verification_summary.agreement_description}</p>
                <dl className="mt-3 grid gap-3 text-sm md:grid-cols-3">
                  <div><dt className="text-xs text-muted">Agreed / examples</dt><dd className="font-mono">{d.verification_summary.agreed}/{d.verification_summary.total_examples}</dd></div>
                  <div><dt className="text-xs text-muted">Unexpected divergences</dt><dd className={`font-mono ${d.verification_summary.unexpected_divergences ? "text-crimson-text" : ""}`}>{d.verification_summary.unexpected_divergences}</dd></div>
                  <div><dt className="text-xs text-muted">Operations tested / untested</dt><dd className="font-mono text-xs">{d.verification_summary.operations_tested.length} / {d.verification_summary.operations_untested.length}</dd></div>
                </dl>
                {d.verification_summary.operations_untested.length > 0 && (
                  <p className="mt-2 text-xs text-amber-text">Untested: <Mono>{d.verification_summary.operations_untested.join(", ")}</Mono></p>
                )}
                <p className="mt-2 text-xs"><Link className="text-violet-text underline" to={`/jobs/${id}/verification`}>Open the Verification Console</Link></p>
              </>
            )}
          </Card>

          <Card title="Counterexamples">
            {isArr(d.counterexamples) ? (
              d.counterexamples.length === 0 ? <p className="text-sm text-muted">None recorded.</p> :
                <ul className="list-disc pl-5 text-sm">{d.counterexamples.map((c, i) => <li key={i} className="font-mono text-xs">{typeof c === "string" ? c : pretty(c)}</li>)}</ul>
            ) : <p className="text-sm text-muted">Not embedded in this report. <Link className="text-violet-text underline" to={`/jobs/${id}/counterexamples`}>Open the Counterexample Inspector</Link>.</p>}
          </Card>

          <Card title={`Repair history (${d.repair_history?.length ?? 0} attempts)`}>
            {!d.repair_history?.length ? <p className="text-sm text-muted">No repair attempts recorded.</p> : (
              <ul className="space-y-1 text-sm">{d.repair_history.map((a) => (
                <li key={a.attempt_number} className="flex flex-wrap items-center gap-2">
                  <span>Attempt {a.attempt_number}</span><Badge tone={a.rejected ? "crimson" : "emerald"}>{a.rejected ? "rejected" : "accepted"}</Badge>
                  <Mono className="text-muted">{a.target_test_id}</Mono>{a.rejection_reason && <span className="text-muted">{a.rejection_reason}</span>}
                </li>))}</ul>
            )}
            <p className="mt-2 text-xs"><Link className="text-violet-text underline" to={`/jobs/${id}/repairs`}>Open Repair History</Link></p>
          </Card>

          <section aria-label="Unresolved issues" className={`rounded-lg border p-4 ${d.unresolved_divergences?.length ? "border-crimson/50 bg-crimson/10" : "border-border bg-surface"}`}>
            <h2 className={`mb-2 text-sm font-semibold ${d.unresolved_divergences?.length ? "text-crimson-text" : ""}`}>Unresolved issues ({d.unresolved_divergences?.length ?? 0})</h2>
            {!d.unresolved_divergences?.length ? <p className="text-sm text-muted">None recorded in this report.</p> : (
              <ul className="space-y-2">{d.unresolved_divergences.map((u, i) => <li key={i}><pre tabIndex={0} className="overflow-x-auto rounded bg-obsidian p-2 font-mono text-xs">{pretty(u)}</pre></li>)}</ul>
            )}
          </section>

          <div className="grid gap-5 md:grid-cols-2">
            <Card title="Database compatibility notes"><List items={d.database_compatibility_notes} empty="None recorded." /></Card>
            {(d.application_checks?.length ?? 0) > 0 && (
              <Card title="Generated application checks">
                <p className="mb-2 text-sm text-muted">The exported application ({d.application_checks_target ?? "as synthesized"}) was compiled, imported, migrated and tested in the sandbox.</p>
                <CheckList checks={d.application_checks!} label="Generated application checks" />
                {(d.application_checks_as_synthesized?.length ?? 0) > 0 && (
                  <>
                    <p className="mb-2 mt-4 text-sm text-muted">Before repair, the application as the model wrote it:</p>
                    <CheckList checks={d.application_checks_as_synthesized!} label="Checks before repair" />
                  </>
                )}
              </Card>
            )}
            <Card title="Known limitations"><List items={d.known_limitations} empty="None recorded." /></Card>
          </div>

          <Card title="Stage statuses">
            {isArr(d.stages) && d.stages.length > 0 ? (
              <ul className="space-y-1 text-sm">{(d.stages as StageRecord[]).map((s) => (
                <li key={s.stage} className="flex flex-wrap items-center gap-2">
                  <span>{STAGE_LABEL[s.stage] ?? s.stage}</span>
                  <Badge tone={s.status === "completed" ? "emerald" : s.status === "failed" ? "crimson" : "amber"}>{s.status}</Badge>
                  {s.note && <span className="text-muted">{s.note}</span>}
                </li>))}</ul>
            ) : <p className="text-sm text-muted">Stage statuses are not included in this report. <Link className="text-violet-text underline" to={`/jobs/${id}/pipeline`}>See the pipeline view</Link>.</p>}
          </Card>

          <Card title="Artifact hashes">
            {!d.artifact_hashes || Object.keys(d.artifact_hashes).length === 0 ? <EmptyState title="No artifact hashes recorded" /> : (
              <table className="w-full">
                <tbody className="divide-y divide-border">{Object.entries(d.artifact_hashes).map(([k, v]) => (
                  <tr key={k}>
                    <td className={`${td} font-mono text-xs text-muted`}>{k}</td>
                    <td className={`${td} break-all font-mono text-xs`}>{v}</td>
                    <td className={`${td} text-right`}><CopyButton text={v} label="Copy" className="shrink-0" /></td>
                  </tr>))}</tbody>
              </table>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
