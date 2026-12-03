import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { BusinessRule, SoftwareDNA, TraceabilityMap } from "../api/types";
import { AiTag, Badge, Card, confTone, EmptyState, List, Loading, Mono, PageHeader, Pre, Unavailable, verifTone } from "../components/ui";
import { ApiError } from "../api/client";
import { sourceLink } from "../lib";

const sel = "rounded border border-border bg-raised px-2 py-1 text-sm text-ink";

function Chain({ rule, id, trace }: { rule: BusinessRule; id: string; trace: TraceabilityMap | null }) {
  const link = trace?.links[rule.rule_id];
  const Step = ({ title, children }: { title: string; children: React.ReactNode }) => (
    <div className="min-w-0 flex-1 rounded border border-border bg-obsidian p-2">
      <p className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted">{title}</p>
      {children}
    </div>
  );
  const none = <p className="text-xs text-muted">none linked</p>;
  return (
    <div className="flex flex-col gap-2 lg:flex-row lg:items-stretch">
      <Step title="Source evidence">
        {rule.source_evidence.length === 0 ? <p className="text-xs text-crimson-text">no evidence recorded</p> : (
          <ul className="space-y-1">{rule.source_evidence.map((e, i) => (
            <li key={i}><Link to={sourceLink(id, e.file_path, e.line_start)} className="break-all font-mono text-xs text-violet-text underline">{e.file_path}:{e.line_start}-{e.line_end}</Link></li>
          ))}</ul>
        )}
      </Step>
      <ArrowRight size={14} className="hidden shrink-0 self-center text-muted lg:block" aria-hidden />
      <Step title="Rule"><Mono>{rule.rule_id}</Mono></Step>
      <ArrowRight size={14} className="hidden shrink-0 self-center text-muted lg:block" aria-hidden />
      <Step title="Requirements">
        {!link || link.requirement_ids.length === 0 ? none : (
          <ul className="flex flex-wrap gap-1">{link.requirement_ids.map((r) => <li key={r}><Badge mono>{r}</Badge></li>)}</ul>
        )}
      </Step>
      <ArrowRight size={14} className="hidden shrink-0 self-center text-muted lg:block" aria-hidden />
      <Step title="Implementation">
        {!link || link.implementation_paths.length === 0 ? none : (
          <ul className="space-y-1">{link.implementation_paths.map((p) => (
            <li key={p}><Link to={`/jobs/${id}/compare?variant=generated&modern=${encodeURIComponent(p)}`} className="break-all font-mono text-xs text-violet-text underline">{p}</Link></li>
          ))}</ul>
        )}
      </Step>
      <ArrowRight size={14} className="hidden shrink-0 self-center text-muted lg:block" aria-hidden />
      <Step title="Verification tests">
        {!link || link.verification_test_ids.length === 0 ? none : (
          <ul className="flex flex-wrap gap-1">{link.verification_test_ids.slice(0, 12).map((t) => <li key={t}><Badge mono>{t}</Badge></li>)}
            {link.verification_test_ids.length > 12 && <li className="text-xs text-muted">+{link.verification_test_ids.length - 12} more</li>}</ul>
        )}
      </Step>
    </div>
  );
}

export function Dna() {
  const { id = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const dna = useApi<SoftwareDNA>(`/jobs/${id}/dna`);
  const trace = useApi<TraceabilityMap>(`/jobs/${id}/traceability`);
  const fConf = sp.get("confidence") ?? "";
  const fCat = sp.get("category") ?? "";
  const fStat = sp.get("status") ?? "";
  const fReq = sp.get("req") ?? "";

  const setF = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    if (v) n.set(k, v); else n.delete(k);
    setSp(n, { replace: true });
  };

  const rules = dna.data?.business_rules ?? [];
  const categories = useMemo(() => [...new Set(rules.map((r) => r.category))].sort(), [rules]);
  const shown = rules.filter((r) =>
    (!fConf || r.confidence === fConf) && (!fCat || r.category === fCat) && (!fStat || r.verification_status === fStat) &&
    (!fReq || trace.data?.links[r.rule_id]?.requirement_ids.includes(fReq)));

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Software DNA & Traceability"
        subtitle="Business rules recovered from the source, each with the evidence it was inferred from."
        right={dna.data ? <AiTag label={`AI-generated · ${dna.data.extraction_model}`} /> : undefined} />
      {dna.loading ? <Loading /> : dna.error ? (
        <Unavailable error={dna.error} what="Software DNA"
          hint={dna.error instanceof ApiError && dna.error.status === 404
            ? "DNA extraction was not performed for this job. Deterministic mode makes no AI calls, so no business rules are inferred."
            : undefined} onRetry={dna.refetch} />
      ) : dna.data && (
        <>
          <div className="mb-4 flex flex-wrap items-end gap-3">
            <label className="text-xs text-muted">Confidence<br />
              <select className={sel} value={fConf} onChange={(e) => setF("confidence", e.target.value)}>
                <option value="">All</option>{["HIGH", "MEDIUM", "LOW"].map((c) => <option key={c}>{c}</option>)}
              </select></label>
            <label className="text-xs text-muted">Category<br />
              <select className={sel} value={fCat} onChange={(e) => setF("category", e.target.value)}>
                <option value="">All</option>{categories.map((c) => <option key={c}>{c}</option>)}
              </select></label>
            <label className="text-xs text-muted">Verification status<br />
              <select className={sel} value={fStat} onChange={(e) => setF("status", e.target.value)}>
                <option value="">All</option>{["PENDING", "VERIFIED", "DIVERGENT", "INCONCLUSIVE"].map((c) => <option key={c}>{c}</option>)}
              </select></label>
            {fReq && <Badge tone="violet" mono>requirement: {fReq}</Badge>}
            {(fConf || fCat || fStat || fReq) && (
              <button onClick={() => setSp({}, { replace: true })} className="rounded border border-border px-2 py-1 text-xs hover:bg-raised">Clear filters</button>
            )}
            <span className="ml-auto text-sm text-muted">{shown.length} of {rules.length} rules</span>
          </div>
          {trace.error && (
            <p className="mb-3 text-sm text-amber-text">Traceability links unavailable ({trace.error.message}); requirement, implementation and test links are not shown.</p>
          )}
          {shown.length === 0 ? <EmptyState title={rules.length === 0 ? "No business rules recorded" : "No rules match the filters"} /> : (
            <ul className="space-y-4">
              {shown.map((r) => (
                <li key={r.rule_id}>
                  <Card>
                    <div className="flex flex-wrap items-center gap-2">
                      <Mono className="font-semibold text-ink">{r.rule_id}</Mono>
                      <span className="font-medium">{r.name}</span>
                      <Badge mono>{r.category}</Badge>
                      <Badge tone={confTone[r.confidence]}>confidence {r.confidence}</Badge>
                      <Badge tone={verifTone[r.verification_status]}>{r.verification_status}</Badge>
                      <Badge title="What the rule was inferred from">{r.inference_basis.replace("_", " ")}</Badge>
                    </div>
                    <p className="mt-2 text-sm text-muted">{r.description}</p>
                    <div className="mt-3 grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                      <Section title="Preconditions"><List items={r.preconditions} /></Section>
                      <Section title="Postconditions"><List items={r.postconditions} /></Section>
                      <Section title="Invariants"><List items={r.invariants} /></Section>
                      <Section title="Error behaviour"><List items={r.error_behavior} /></Section>
                      <Section title="Inputs"><List items={r.inputs} /></Section>
                      <Section title="Outputs"><List items={r.outputs} /></Section>
                    </div>
                    {r.unresolved_ambiguities.length > 0 && (
                      <div className="mt-3 rounded border border-amber/40 bg-amber/10 p-2">
                        <p className="text-xs font-medium text-amber-text">Unresolved ambiguities</p>
                        <List items={r.unresolved_ambiguities} />
                      </div>
                    )}
                    {r.source_evidence.length > 0 && (
                      <details className="mt-3">
                        <summary className="cursor-pointer text-xs text-muted">Evidence snippets ({r.source_evidence.length})</summary>
                        <div className="mt-2 space-y-2">{r.source_evidence.map((e, i) => (
                          <div key={i}><p className="mb-1 font-mono text-xs text-muted">{e.file_path}:{e.line_start}-{e.line_end}</p><Pre>{e.snippet}</Pre></div>
                        ))}</div>
                      </details>
                    )}
                    <div className="mt-4"><Chain rule={r} id={id} trace={trace.data} /></div>
                  </Card>
                </li>
              ))}
            </ul>
          )}
          {(dna.data.business_invariants.length > 0 || dna.data.state_transitions.length > 0) && (
            <div className="mt-5 grid gap-4 md:grid-cols-2">
              <Card title="Business invariants"><List items={dna.data.business_invariants} /></Card>
              <Card title="State transitions">
                {dna.data.state_transitions.length === 0 ? <p className="text-sm text-muted">None recorded.</p> : (
                  <ul className="space-y-1 text-sm">{dna.data.state_transitions.map((s, i) => (
                    <li key={i}><Mono>{s.from_state} → {s.to_state}</Mono> <span className="text-muted">on {s.trigger}</span></li>
                  ))}</ul>
                )}
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <div><p className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">{title}</p>{children}</div>;
}
