import { useEffect, useRef } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, Circle, Loader2, MinusCircle, XCircle, HelpCircle } from "lucide-react";
import { usePipelineEvents, type StageStatus, type StageView } from "../hooks/usePipelineEvents";
import { useAppCtx } from "../components/useAppCtx";
import { Badge, Card, ErrorState, PageHeader, type Tone } from "../components/ui";
import { fmtDate, fmtDuration, parseTs, PIPELINE_STAGES, STAGE_LABEL } from "../lib";
import { TERMINAL_STAGES, type PipelineStage } from "../api/types";

type Shown = StageStatus | "unrecorded";

const statusTone: Record<Shown, Tone> = {
  pending: "neutral", running: "violet", complete: "emerald", skipped: "amber", failed: "crimson", unrecorded: "neutral",
};

function StatusIcon({ s }: { s: Shown }) {
  const p = { size: 18, "aria-hidden": true } as const;
  switch (s) {
    case "running": return <Loader2 {...p} className="animate-spin text-violet-text" />;
    case "complete": return <CheckCircle2 {...p} className="text-emerald-text" />;
    case "failed": return <XCircle {...p} className="text-crimson-text" />;
    case "skipped": return <MinusCircle {...p} className="text-amber-text" />;
    case "unrecorded": return <HelpCircle {...p} className="text-muted" />;
    default: return <Circle {...p} className="text-muted" />;
  }
}

export function Pipeline() {
  const { id } = useParams();
  const { job, jobError, refetchJob } = useAppCtx();
  const ev = usePipelineEvents(id, refetchJob);
  const logRef = useRef<HTMLOListElement>(null);

  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }); }, [ev.events.length]);

  const jobIdx = job ? PIPELINE_STAGES.indexOf(job.stage) : -1;
  const jobTerminal = job ? TERMINAL_STAGES.includes(job.stage) : false;

  function resolve(stage: PipelineStage, i: number): { shown: Shown; view?: StageView; note?: string | null; completedAt?: string | null } {
    const view = ev.stages[stage];
    const rec = job?.stages?.find((r) => r.stage === stage);
    if (rec) {
      const shown: Shown = rec.status === "completed" ? "complete" : rec.status;
      return { shown: view?.status === "failed" ? "failed" : shown, view, note: rec.note, completedAt: rec.completed_at };
    }
    if (view && view.status !== "pending") return { shown: view.status, view };
    const ahead = jobTerminal || (jobIdx > i);
    return { shown: ahead ? "unrecorded" : "pending", view };
  }

  const finalStage = ev.terminal ?? (job && jobTerminal ? job.stage : null);

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="Pipeline Timeline"
        subtitle="State changes appear only when the backend emits an event. Elapsed time is computed from event timestamps."
        right={<Badge tone={ev.connection === "open" ? "emerald" : ev.connection === "closed" ? "neutral" : "amber"}
          title="Server-sent events connection">events: {ev.connection}</Badge>} />

      {jobError && <div className="mb-4"><ErrorState error={jobError} what="job" onRetry={refetchJob} /></div>}
      {ev.connection === "gave_up" && (
        <div role="alert" className="mb-4 rounded border border-amber/40 bg-amber/10 p-3 text-sm text-amber-text">
          Live event stream disconnected after 10 reconnect attempts. Reload the page to resume; the job state shown may be stale.
        </div>
      )}
      {job?.notes && job.notes.length > 0 && (
        <Card title="Job notes" className="mb-4">
          <ul className="list-disc pl-5 text-sm">{job.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
        </Card>
      )}
      {job?.error && (
        <div role="alert" className="mb-4 rounded border border-crimson/40 bg-crimson/10 p-3 text-sm text-crimson-text">
          Job error: <span className="font-mono text-xs">{JSON.stringify(job.error)}</span>
        </div>
      )}

      <ol className="space-y-3">
        {PIPELINE_STAGES.map((stage, i) => {
          const { shown, view, note, completedAt } = resolve(stage, i);
          const elapsed = view?.startedAt != null
            ? ((view.endedAt ?? view.lastEventAt ?? view.startedAt) - view.startedAt) : null;
          const p = view?.progress;
          return (
            <li key={stage}>
              <Card className="!p-0">
                <div className="flex items-start gap-3 p-4">
                  <StatusIcon s={shown} />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium">{STAGE_LABEL[stage]}</span>
                      <span className="font-mono text-xs text-muted">{stage}</span>
                      <Badge tone={statusTone[shown]}>{shown === "unrecorded" ? "no record" : shown}</Badge>
                      {elapsed != null && <span className="ml-auto font-mono text-xs text-muted">{fmtDuration(elapsed)}</span>}
                    </div>
                    {view?.message && <p className="mt-1 break-words text-sm text-muted">{view.message}</p>}
                    {note && <p className="mt-1 text-sm text-amber-text">{shown === "skipped" ? "Skipped: " : ""}{note}</p>}
                    {completedAt && <p className="mt-1 text-xs text-muted">recorded {fmtDate(completedAt)}</p>}
                    {view?.error && (
                      <p className="mt-1 text-sm text-crimson-text">{view.error.code}: {view.error.message}{view.error.detail ? ` (${view.error.detail})` : ""}</p>
                    )}
                    {p && p.total ? (
                      <div className="mt-2">
                        <div role="progressbar" aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.completed}
                          aria-label={`${STAGE_LABEL[stage]} progress`} className="h-1.5 rounded bg-raised">
                          <div className="h-1.5 rounded bg-violet" style={{ width: `${Math.min(100, (p.completed / p.total) * 100)}%` }} />
                        </div>
                        <p className="mt-1 font-mono text-xs text-muted">{p.completed}/{p.total} {p.unit}</p>
                      </div>
                    ) : p ? <p className="mt-1 font-mono text-xs text-muted">{p.completed} {p.unit}</p> : null}
                  </div>
                </div>
              </Card>
            </li>
          );
        })}
        <li>
          <Card className={finalStage === "FAILED" ? "!border-crimson/50" : finalStage === "VERIFIED" ? "!border-emerald/50" : ""}>
            <div className="flex items-center gap-3">
              {finalStage ? <StatusIcon s={finalStage === "FAILED" ? "failed" : "complete"} /> : <Circle size={18} className="text-muted" aria-hidden />}
              <span className="text-sm font-medium">Final state</span>
              {finalStage
                ? <Badge tone={finalStage === "VERIFIED" ? "emerald" : finalStage === "FAILED" ? "crimson" : "amber"}>{STAGE_LABEL[finalStage]}</Badge>
                : <Badge>pending</Badge>}
            </div>
            {finalStage === "PARTIALLY_VERIFIED" && (
              <p className="mt-2 text-sm text-muted">Partially verified means some operations, cases or reasons remain unresolved. See the Verification view for the specific reasons.</p>
            )}
          </Card>
        </li>
      </ol>

      <Card title="Event log" className="mt-5">
        {ev.events.length === 0 ? <p className="text-sm text-muted">No events received yet.</p> : (
          <ol tabIndex={0} ref={logRef} aria-live="off" className="max-h-72 space-y-1 overflow-y-auto font-mono text-xs">
            {ev.events.map((e, i) => (
              <li key={i} className="flex gap-2">
                <span className="shrink-0 text-muted">{new Date(parseTs(e.timestamp)).toLocaleTimeString()}</span>
                <span className="shrink-0 text-violet-text">{e.stage}</span>
                <span className="shrink-0 text-muted">{e.event_type}</span>
                <span className={e.event_type === "STAGE_FAILED" ? "text-crimson-text" : "text-ink"}>
                  {e.message}{e.progress ? ` [${e.progress.completed}${e.progress.total ? `/${e.progress.total}` : ""} ${e.progress.unit}]` : ""}
                </span>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  );
}
