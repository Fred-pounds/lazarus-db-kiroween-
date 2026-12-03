import { useParams } from "react-router-dom";
import { CheckCircle2, XCircle } from "lucide-react";
import { useApi } from "../hooks/useApi";
import type { RepairsResponse } from "../api/types";
import { Badge, Card, EmptyState, List, Loading, Mono, PageHeader, Unavailable } from "../components/ui";

function Diff({ text }: { text: string }) {
  if (!text.trim()) return <p className="text-xs text-muted">No diff recorded for this attempt.</p>;
  return (
    <pre tabIndex={0} className="overflow-x-auto rounded border border-border bg-obsidian py-1 font-mono text-xs leading-relaxed">
      {text.split("\n").map((l, i) => {
        const cls = l.startsWith("+++") || l.startsWith("---") ? "text-muted"
          : l.startsWith("+") ? "bg-emerald/15 text-emerald-text"
          : l.startsWith("-") ? "bg-crimson/15 text-crimson-text"
          : l.startsWith("@@") ? "text-violet-text" : "text-ink";
        return <div key={i} className={`px-3 ${cls}`}>{l || " "}</div>;
      })}
    </pre>
  );
}

function Proposer({ name }: { name?: string | null }) {
  if (!name) return <Badge>proposer not recorded</Badge>;
  if (name.toLowerCase().includes("not ai")) return <Badge tone="neutral" title={name}>Rule-based (not AI)</Badge>;
  if (name.startsWith("ai:")) return <Badge tone="violet" title={name}>AI proposer · {name.slice(3)}</Badge>;
  return <Badge title="Proposer type not classified">{name}</Badge>;
}

export function Repairs() {
  const { id = "" } = useParams();
  const r = useApi<RepairsResponse>(`/jobs/${id}/repairs`);
  const d = r.data;

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="Repair History"
        subtitle="Bounded repair attempts. A patch is accepted only if its target test passes with no regressions against the sealed baseline." />
      {r.loading ? <Loading /> : r.error ? <Unavailable error={r.error} what="Repairs" onRetry={r.refetch} hint="Verification not performed for this job." /> : d && !d.performed ? (
        <EmptyState title="No repair performed">{d.reason}</EmptyState>
      ) : d && d.performed && (
        <>
          {d.is_controlled_demonstration && (
            <div role="note" className="mb-4 rounded border border-amber/40 bg-amber/10 px-4 py-2 text-sm font-medium text-amber-text">
              Controlled Demonstration — Seeded Defect
            </div>
          )}
          <Card className="mb-5">
            <div className="flex flex-wrap items-center gap-2">
              <Proposer name={d.proposer} />
              <Badge tone={d.baseline_integrity_verified === false ? "crimson" : "emerald"}>
                baseline integrity: {d.baseline_integrity_verified === undefined ? "not reported" : d.baseline_integrity_verified ? "verified" : "NOT verified"}
              </Badge>
              <span className="text-sm text-muted">{d.attempts.length} attempts used (up to {d.max_attempts} per divergence group)</span>
            </div>
            <div className="mt-4 grid gap-4 md:grid-cols-2">
              <div><p className="mb-1 text-xs font-medium uppercase text-muted">Resolved ({d.resolved_divergences.length})</p>
                <List items={d.resolved_divergences} empty="None resolved." /></div>
              <div><p className={`mb-1 text-xs font-medium uppercase ${d.unresolved_divergences.length ? "text-crimson-text" : "text-muted"}`}>Unresolved ({d.unresolved_divergences.length})</p>
                <List items={d.unresolved_divergences} empty="None unresolved." /></div>
            </div>
            {(d.protocol_violations?.length ?? 0) > 0 && (
              <div className="mt-4 rounded border border-crimson/40 bg-crimson/10 p-2">
                <p className="text-xs font-medium text-crimson-text">Protocol violations</p><List items={d.protocol_violations} />
              </div>
            )}
          </Card>

          <Card title="Held-out final evaluation" className="mb-5">
            {d.final_evaluation_examples === undefined ? <p className="text-sm text-muted">Not reported.</p> : (
              <>
                <p className="text-sm"><span className="font-mono">{d.final_evaluation_examples}</span> examples on a held-out seed never shown to the proposer:
                  {" "}<span className={`font-mono ${d.final_evaluation_divergences ? "text-crimson-text" : ""}`}>{d.final_evaluation_divergences ?? 0}</span> unexpected divergences,
                  {" "}<span className="font-mono">{d.final_evaluation_inconclusive ?? 0}</span> inconclusive.</p>
                <p className="mt-1 text-xs text-muted">Evidence within the tested scope only; not a proof of equivalence.</p>
              </>
            )}
          </Card>

          {d.attempts.length === 0 ? <EmptyState title="No attempts recorded" /> : (
            <ol className="relative space-y-5 border-l border-border pl-6">
              {d.attempts.map((a) => {
                const accepted = !a.rejected;
                return (
                  <li key={a.attempt_number} className="relative">
                    <span className="absolute -left-[2.15rem] top-3 grid size-6 place-items-center rounded-full bg-obsidian">
                      {accepted ? <CheckCircle2 size={20} className="text-emerald-text" aria-hidden /> : <XCircle size={20} className="text-crimson-text" aria-hidden />}
                    </span>
                    <Card>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">Attempt {a.attempt_number}</span>
                        <Badge tone={accepted ? "emerald" : "crimson"}>{accepted ? "accepted" : "rejected"}</Badge>
                        <Badge tone={a.target_test_passed ? "emerald" : "crimson"}>target test {a.target_test_passed ? "passed" : "failed"}</Badge>
                        {!a.patch_applied && <Badge tone="amber">patch not applied</Badge>}
                        {a.associated_rule_id && <Badge mono>{a.associated_rule_id}</Badge>}
                      </div>
                      <p className="mt-2 text-xs text-muted">Target test: <Mono className="text-ink">{a.target_test_id}</Mono></p>
                      <p className={`mt-1 text-xs ${a.regressions_introduced.length ? "text-crimson-text" : "text-muted"}`}>
                        Regressions introduced: <span className="font-mono">{a.regressions_introduced.length}</span>
                        {a.regressions_introduced.length > 0 && <> ({a.regressions_introduced.slice(0, 10).join(", ")}{a.regressions_introduced.length > 10 ? ", …" : ""})</>}
                      </p>
                      {a.rejection_reason && <p className="mt-2 rounded border border-crimson/40 bg-crimson/10 p-2 text-sm text-crimson-text">{a.rejection_reason}</p>}
                      <div className="mt-3"><Diff text={a.patch_diff} /></div>
                    </Card>
                  </li>
                );
              })}
            </ol>
          )}
        </>
      )}
    </div>
  );
}
