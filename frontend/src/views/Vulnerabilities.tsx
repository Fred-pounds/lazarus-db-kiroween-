import { Fragment, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { AutopsyReport } from "../api/types";
import { Badge, Card, confTone, EmptyState, List, Loading, Mono, PageHeader, Pre, sevTone, td, th, Unavailable } from "../components/ui";
import { sourceLink } from "../lib";

export function Vulnerabilities() {
  const { id = "" } = useParams();
  const r = useApi<AutopsyReport>(`/jobs/${id}/autopsy`);
  const [open, setOpen] = useState<string | null>(null);

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Vulnerability Inspector"
        subtitle="Findings from static analysis. Source code is never executed in this stage." />
      {r.loading ? <Loading /> : r.error ? <Unavailable error={r.error} what="Autopsy report" onRetry={r.refetch} /> : r.data && (
        <div className="space-y-5">
          <Card title={`Findings (${r.data.vulnerability_findings.length})`}>
            {r.data.vulnerability_findings.length === 0 ? (
              <EmptyState title="No findings reported">The analyser reported no vulnerabilities. Check the analysis limitations below before treating this as a clean result.</EmptyState>
            ) : (
              <div tabIndex={0} className="overflow-x-auto">
                <table className="w-full min-w-[56rem] text-left">
                  <thead className="border-b border-border"><tr>
                    <th className={th}>Severity</th><th className={th}>Confidence</th><th className={th}>Category</th>
                    <th className={th}>Description</th><th className={th}>Location</th>
                  </tr></thead>
                  <tbody className="divide-y divide-border">
                    {r.data.vulnerability_findings.map((f) => (
                      <Fragment key={f.finding_id}>
                        <tr>
                          <td className={td}><Badge tone={sevTone[f.severity]}>{f.severity}</Badge></td>
                          <td className={td}><Badge tone={confTone[f.confidence]}>{f.confidence}</Badge></td>
                          <td className={td}><Mono>{f.category}</Mono></td>
                          <td className={td}>
                            <button aria-expanded={open === f.finding_id} onClick={() => setOpen(open === f.finding_id ? null : f.finding_id)}
                              className="text-left text-ink underline decoration-border underline-offset-2 hover:decoration-violet-text">
                              {f.description}
                            </button>
                            <div className="mt-0.5"><Mono className="text-muted">{f.finding_id}</Mono></div>
                          </td>
                          <td className={td}>
                            <Link to={sourceLink(id, f.file_path, f.line_start)} className="font-mono text-xs text-violet-text underline">
                              {f.file_path}:{f.line_start}{f.line_end !== f.line_start ? `-${f.line_end}` : ""}
                            </Link>
                          </td>
                        </tr>
                        {open === f.finding_id && (
                          <tr><td colSpan={5} className="bg-obsidian px-3 py-3">
                            <p className="mb-1 text-xs font-medium text-muted">Evidence</p>
                            <Pre>{f.evidence_snippet}</Pre>
                            <p className="mb-1 mt-3 text-xs font-medium text-muted">Remediation</p>
                            <p className="text-sm">{f.remediation}</p>
                            {f.variables_involved.length > 0 && (
                              <p className="mt-2 text-xs text-muted">Variables: <Mono className="text-ink">{f.variables_involved.join(", ")}</Mono></p>
                            )}
                          </td></tr>
                        )}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <div className="grid gap-5 md:grid-cols-2">
            <Card title="Detected languages">
              {r.data.detected_languages.length === 0 ? <p className="text-sm text-muted">None detected.</p> : (
                <ul className="space-y-1 text-sm">{r.data.detected_languages.map((l, i) => (
                  <li key={i} className="flex items-center gap-2"><Mono>{l.language} {l.version}</Mono><Badge tone={confTone[l.confidence]}>{l.confidence}</Badge></li>
                ))}</ul>
              )}
              <p className="mt-3 text-xs text-muted">Source hash: <Mono className="break-all text-ink">{r.data.source_hash}</Mono></p>
              <p className="mt-1 text-xs text-muted">Supported for dynamic execution: <span className="text-ink">{r.data.supported_execution ? "yes" : "no"}</span></p>
            </Card>
            <Card title="Analysis limitations">
              <List items={r.data.analysis_limitations} empty="No limitations recorded." />
            </Card>
            <Card title={`Unsupported constructs (${r.data.unsupported_constructs.length})`}>
              {r.data.unsupported_constructs.length === 0 ? <p className="text-sm text-muted">None recorded.</p> : (
                <ul className="space-y-2 text-sm">{r.data.unsupported_constructs.map((u, i) => (
                  <li key={i}>
                    <Link to={sourceLink(id, u.file_path, u.line)} className="font-mono text-xs text-violet-text underline">{u.file_path}:{u.line}</Link>
                    <span className="ml-2 font-mono text-xs">{u.construct}</span>
                    <p className="text-muted">{u.description}</p>
                  </li>
                ))}</ul>
              )}
            </Card>
            <Card title={`Entry points (${r.data.entry_points.length})`}>
              {r.data.entry_points.length === 0 ? <p className="text-sm text-muted">None recorded.</p> : (
                <ul className="space-y-1 text-sm">{r.data.entry_points.map((e, i) => (
                  <li key={i}><Link to={sourceLink(id, e.file_path, e.line)} className="font-mono text-xs text-violet-text underline">{e.file_path}:{e.line}</Link> <span className="text-muted">{e.pattern}</span></li>
                ))}</ul>
              )}
            </Card>
          </div>

          <Card title={`Database schema (${r.data.schema_items.length} tables)`}>
            {r.data.schema_items.length === 0 ? <p className="text-sm text-muted">No schema detected.</p> : (
              <div className="grid gap-4 md:grid-cols-2">
                {r.data.schema_items.map((t) => (
                  <div key={t.table_name} className="rounded border border-border p-3">
                    <div className="flex items-center justify-between">
                      <Mono className="font-semibold text-ink">{t.table_name}</Mono>
                      <Link to={sourceLink(id, t.source_file, t.line_start)} className="font-mono text-xs text-violet-text underline">{t.source_file}:{t.line_start}</Link>
                    </div>
                    <table className="mt-2 w-full text-xs">
                      <tbody>{t.columns.map((c) => (
                        <tr key={c.name} className="border-t border-border">
                          <td className="py-1 pr-2 font-mono">{c.name}</td>
                          <td className="py-1 pr-2 font-mono text-muted">{c.type}</td>
                          <td className="py-1 text-muted">{[c.primary_key && "PK", !c.nullable && "NOT NULL"].filter(Boolean).join(" ")}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                    {t.detected_constraints.length > 0 && <p className="mt-2 text-xs text-muted">Constraints: {t.detected_constraints.join("; ")}</p>}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card title={`Dependencies (${r.data.dependencies.length})`}>
            {r.data.dependencies.length === 0 ? <p className="text-sm text-muted">None detected.</p> : (
              <ul className="flex flex-wrap gap-2">{r.data.dependencies.map((d, i) => (
                <li key={i}><Badge mono title={`from ${d.source}`}>{d.name}{d.version ? `@${d.version}` : ""}</Badge></li>
              ))}</ul>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
