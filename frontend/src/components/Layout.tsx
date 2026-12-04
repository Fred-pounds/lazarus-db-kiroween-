import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useMatch, Link } from "react-router-dom";
import { ErrorBoundary } from "./ErrorBoundary";
import {
  Activity, Bug, Code2, Dna, FileCode2, FileText, FlaskConical, GitCompare, Home, Menu,
  ScrollText, ShieldAlert, Wrench, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { useApi } from "../hooks/useApi";
import { TERMINAL_STAGES } from "../api/types";
import type { AppConfig, Job } from "../api/types";
import { Badge } from "./ui";
import { ModeBadge } from "./ModeBadge";
import { shortId, STAGE_LABEL } from "../lib";

export interface AppCtx {
  config: AppConfig | null;
  configError: string | null;
  job: Job | null;
  jobError: Error | null;
  refetchJob: () => void;
}

const JOB_NAV: { to: string; label: string; icon: LucideIcon }[] = [
  { to: "pipeline", label: "Pipeline", icon: Activity },
  { to: "source", label: "Source Explorer", icon: Code2 },
  { to: "vulnerabilities", label: "Vulnerabilities", icon: ShieldAlert },
  { to: "dna", label: "Software DNA", icon: Dna },
  { to: "specs", label: "Specifications", icon: FileText },
  { to: "compare", label: "Source Comparison", icon: GitCompare },
  { to: "verification", label: "Verification", icon: FlaskConical },
  { to: "counterexamples", label: "Counterexamples", icon: Bug },
  { to: "repairs", label: "Repair History", icon: Wrench },
  { to: "report", label: "Report", icon: ScrollText },
];

const linkCls = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-2.5 rounded-md px-3 py-2 text-sm ${
    isActive ? "bg-raised text-ink" : "text-muted hover:bg-raised hover:text-ink"}`;

export function Layout() {
  const location = useLocation();
  const match = useMatch("/jobs/:id/*");
  const jobId = match?.params.id;
  const [open, setOpen] = useState(false);
  const cfg = useApi<AppConfig>("/config");
  const jobApi = useApi<Job>(jobId ? `/jobs/${encodeURIComponent(jobId)}` : null);
  const job = jobApi.data;
  const running = !!job && !TERMINAL_STAGES.includes(job.stage);
  const refetchJob = jobApi.refetch;

  // While a job runs, keep its header current on every view, not only on the Pipeline view.
  useEffect(() => {
    if (!running) return;
    const t = window.setInterval(refetchJob, 2000);
    return () => window.clearInterval(t);
  }, [running, refetchJob]);

  // Views other than the Pipeline fetch their data once; remount them when the stage changes so a
  // view opened mid-run shows the new artifacts instead of a stale "not available".
  const onPipeline = location.pathname.endsWith("/pipeline");
  const viewKey = onPipeline ? location.pathname : `${location.pathname}@${job?.stage ?? ""}`;

  const ctx: AppCtx = {
    config: cfg.data,
    configError: cfg.error ? cfg.error.message : null,
    job,
    jobError: jobApi.error,
    refetchJob: jobApi.refetch,
  };

  const nav = (
    <nav aria-label="Primary" className="flex flex-col gap-1 p-3">
      <NavLink to="/" end className={linkCls} onClick={() => setOpen(false)}>
        <Home size={16} aria-hidden /> Input Workspace
      </NavLink>
      <p className="mt-4 mb-1 px-3 text-xs font-medium uppercase tracking-wide text-muted">
        Job {jobId ? <span className="font-mono normal-case">{shortId(jobId)}</span> : ""}
      </p>
      {JOB_NAV.map(({ to, label, icon: Icon }) =>
        jobId ? (
          <NavLink key={to} to={`/jobs/${jobId}/${to}`} className={linkCls} onClick={() => setOpen(false)}>
            <Icon size={16} aria-hidden /> {label}
          </NavLink>
        ) : (
          <span key={to} aria-disabled="true" title="Select or start a job first"
            className="flex cursor-not-allowed items-center gap-2.5 rounded-md px-3 py-2 text-sm text-muted italic">
            <Icon size={16} aria-hidden /> {label}
          </span>
        ))}
    </nav>
  );

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 overflow-y-auto border-r border-border bg-surface md:block">
        <Brand />
        {nav}
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <button aria-label="Close navigation" className="absolute inset-0 bg-black/60" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-64 overflow-y-auto border-r border-border bg-surface">
            <div className="flex items-center justify-between pr-3">
              <Brand />
              <button aria-label="Close navigation" onClick={() => setOpen(false)} className="rounded p-1 text-muted hover:bg-raised">
                <X size={18} aria-hidden />
              </button>
            </div>
            {nav}
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center gap-2 border-b border-border bg-surface px-4 py-2.5">
          <button aria-label="Open navigation" onClick={() => setOpen(true)}
            className="rounded p-1 text-muted hover:bg-raised md:hidden">
            <Menu size={20} aria-hidden />
          </button>
          {jobId ? (
            <>
              <span className="text-xs text-muted">Job</span>
              <span className="font-mono text-sm" title={jobId}>{shortId(jobId)}</span>
              {job && <ModeBadge mode={job.execution_mode} />}
              {job && <Badge mono title="Current pipeline stage">{STAGE_LABEL[job.stage] ?? job.stage}</Badge>}
              {job?.replay_of && (
                <Badge tone="amber" title="This job replays a recorded run">
                  replay of <Link to={`/jobs/${job.replay_of}/pipeline`} className="font-mono underline">{shortId(job.replay_of)}</Link>
                </Badge>
              )}
            </>
          ) : (
            <span className="text-sm text-muted">No job selected</span>
          )}
          <div className="ml-auto flex items-center gap-2">
            {cfg.data?.demo_mode === "restricted" && (
              <Badge tone="amber" title={cfg.data.restrictions.join(" ") || "Dynamic verification is limited to approved samples."}>
                Demo Mode: Restricted Execution
              </Badge>
            )}
          </div>
        </header>

        {job?.is_controlled_demonstration && (
          <div role="note" className="flex items-center gap-2 border-b border-amber/40 bg-amber/10 px-4 py-2 text-sm font-medium text-amber-text">
            <FileCode2 size={16} aria-hidden /> Controlled Demonstration — Seeded Defect
            <span className="font-normal text-muted">The defect was deliberately planted; it was not discovered.</span>
          </div>
        )}

        <main tabIndex={0} aria-label="Main content" className="min-h-0 flex-1 overflow-y-auto p-4 md:p-6">
          <ErrorBoundary resetKey={location.pathname}><Outlet key={viewKey} context={ctx} /></ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2 px-5 py-4">
      <span className="grid size-7 place-items-center rounded-md bg-violet font-mono text-sm font-bold text-white" aria-hidden>L</span>
      <span className="font-semibold tracking-tight">Lazarus DB</span>
    </Link>
  );
}
