import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Play, Upload } from "lucide-react";
import { api, ApiError } from "../api/client";
import { useApi } from "../hooks/useApi";
import type { ExecutionModeApi, ExecutionModeLabel, Job, JobCreated, ModeAvailability, SampleInfo } from "../api/types";
import { Badge, Card, ErrorState, Loading, PageHeader, EmptyState } from "../components/ui";
import { ModeBadge, modeExplanation } from "../components/ModeBadge";
import { useAppCtx } from "../components/useAppCtx";
import { fmtDate, shortId, STAGE_LABEL } from "../lib";

const MODES: ExecutionModeLabel[] = ["LIVE", "DETERMINISTIC", "REPLAY"];
const RESTRICTION = "Uploaded and pasted code is analysed statically only; dynamic verification is restricted to approved sample applications.";

export function Home() {
  const nav = useNavigate();
  const { config, configError } = useAppCtx();
  const samples = useApi<SampleInfo[]>("/samples");
  const jobs = useApi<Job[]>("/jobs");

  const [mode, setMode] = useState<ExecutionModeLabel | null>(null);
  const [sampleId, setSampleId] = useState<string | null>(null);
  const [paste, setPaste] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiError | null>(null);

  // /config may be missing (older backend): then availability is unknown and every mode stays selectable.
  const availability = (m: ExecutionModeLabel): ModeAvailability | null =>
    config?.execution_modes.find((x) => x.mode === m) ?? null;
  const isAvailable = (m: ExecutionModeLabel) => (availability(m)?.available ?? true);

  useEffect(() => {
    if (mode && isAvailable(mode)) return;
    setMode(MODES.find(isAvailable) ?? null);
  }, [config]); // eslint-disable-line react-hooks/exhaustive-deps

  const apiMode = (mode?.toLowerCase() ?? "deterministic") as ExecutionModeApi;

  async function run(fn: () => Promise<JobCreated>) {
    setBusy(true); setErr(null);
    try {
      const r = await fn();
      nav(`/jobs/${r.job_id}/pipeline`);
    } catch (e) {
      setErr(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally { setBusy(false); }
  }

  const startSample = () => sampleId && run(() => api.post<JobCreated>("/jobs", {
    source_type: "sample", sample_id: sampleId, execution_mode: apiMode }));
  const startPaste = () => run(() => api.post<JobCreated>("/jobs", {
    source_type: "paste", source_text: paste, execution_mode: apiMode }));
  const startUpload = () => {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("execution_mode", apiMode);
    return run(() => api.upload<JobCreated>("/jobs/upload", form));
  };

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Input Workspace"
        subtitle="Recover business rules from legacy code, generate a modern application and measure behavioural agreement independently." />

      {err && <div className="mb-4"><ErrorState error={err} what="job (start request failed)" /></div>}

      <Card title="Execution mode" className="mb-5">
        {configError && (
          <p className="mb-3 text-sm text-amber-text">
            /config unavailable ({configError}). Mode availability is unknown; the server will reject unsupported modes.
          </p>
        )}
        <div role="radiogroup" aria-label="Execution mode" className="grid gap-3 md:grid-cols-3">
          {MODES.map((m) => {
            const a = availability(m);
            const ok = isAvailable(m);
            const sel = mode === m;
            return (
              <button key={m} role="radio" aria-checked={sel} disabled={!ok} onClick={() => setMode(m)}
                className={`rounded-lg border p-3 text-left ${sel ? "border-violet bg-violet/10" : "border-border bg-raised"} ${
                  ok ? "hover:border-violet-text" : "cursor-not-allowed opacity-60"}`}>
                <div className="flex items-center justify-between">
                  <ModeBadge mode={m} />
                  <Badge tone={ok ? "emerald" : "neutral"}>{a ? (ok ? "available" : "unavailable") : "unknown"}</Badge>
                </div>
                <p className="mt-2 text-xs text-muted">{modeExplanation(m)}</p>
                {a?.reason && <p className="mt-1 text-xs text-ink">{a.reason}</p>}
              </button>
            );
          })}
        </div>
        {config && (
          <p className="mt-3 text-xs text-muted">
            AI provider: <span className="font-mono text-ink">{config.ai_configured ? config.ai_provider ?? "configured" : "not configured"}</span>
          </p>
        )}
        {config && config.restrictions.length > 0 && (
          <ul className="mt-2 list-disc pl-5 text-xs text-muted">{config.restrictions.map((r) => <li key={r}>{r}</li>)}</ul>
        )}
      </Card>

      <h2 className="mb-2 text-sm font-semibold">Sample applications</h2>
      {samples.loading ? <Loading /> : samples.error ? <ErrorState error={samples.error} what="samples" onRetry={samples.refetch} /> : (
        <div className="mb-3 grid gap-3 md:grid-cols-2">
          {(samples.data ?? []).map((s) => {
            const sel = sampleId === s.sample_id;
            return (
              <button key={s.sample_id} aria-pressed={sel} onClick={() => setSampleId(s.sample_id)}
                className={`rounded-lg border p-4 text-left ${sel ? "border-violet bg-violet/10" : "border-border bg-surface hover:border-violet-text"}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{s.name}</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  <Badge mono>{s.language}</Badge>
                  {s.is_controlled_demonstration && <Badge tone="amber">Controlled Demonstration — Seeded Defect</Badge>}
                </div>
                <p className="mt-2 text-sm text-muted">{s.description}</p>
                <ul className="mt-2 flex flex-wrap gap-1.5">
                  {s.features.map((f) => <li key={f}><Badge>{f}</Badge></li>)}
                </ul>
              </button>
            );
          })}
        </div>
      )}
      <button disabled={!sampleId || !mode || busy} onClick={startSample}
        className="mb-6 inline-flex items-center gap-2 rounded-md bg-violet px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">
        <Play size={14} aria-hidden /> Start with selected sample
      </button>

      <div className="mb-6 grid gap-4 lg:grid-cols-2">
        <Card title="Paste source (static analysis)">
          <label htmlFor="paste" className="sr-only">Python or SQL source</label>
          <textarea id="paste" value={paste} onChange={(e) => setPaste(e.target.value)} rows={10} spellCheck={false}
            placeholder="Paste legacy Python 2 / SQL source here"
            className="w-full rounded border border-border bg-obsidian p-2 font-mono text-xs text-ink placeholder:text-muted" />
          <p className="mt-2 text-xs text-muted">{RESTRICTION}</p>
          <button disabled={!paste.trim() || !mode || busy} onClick={startPaste}
            className="mt-3 inline-flex items-center gap-2 rounded-md bg-violet px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">
            <Play size={14} aria-hidden /> Analyse pasted source
          </button>
        </Card>
        <Card title="Upload ZIP (static analysis)">
          <label htmlFor="zip" className="mb-1 block text-xs text-muted">ZIP archive of the repository</label>
          <input id="zip" type="file" accept=".zip,application/zip" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm text-muted file:mr-3 file:rounded file:border file:border-border file:bg-raised file:px-3 file:py-1.5 file:text-ink" />
          <p className="mt-3 text-xs text-muted">{RESTRICTION}</p>
          <button disabled={!file || !mode || busy} onClick={startUpload}
            className="mt-3 inline-flex items-center gap-2 rounded-md bg-violet px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">
            <Upload size={14} aria-hidden /> Upload and analyse
          </button>
        </Card>
      </div>

      <Card title="Recent jobs">
        {jobs.loading ? <Loading /> : jobs.error ? <ErrorState error={jobs.error} what="recent jobs" onRetry={jobs.refetch} /> :
          (jobs.data ?? []).length === 0 ? <EmptyState title="No jobs yet">Start one from a sample, pasted source or an upload.</EmptyState> : (
            <ul className="divide-y divide-border">
              {jobs.data!.map((j) => (
                <li key={j.job_id} className="flex flex-wrap items-center gap-2 py-2 text-sm">
                  <Link to={`/jobs/${j.job_id}/pipeline`} className="font-mono text-violet-text underline">{shortId(j.job_id)}</Link>
                  <ModeBadge mode={j.execution_mode} />
                  <Badge>{STAGE_LABEL[j.stage] ?? j.stage}</Badge>
                  <span className="text-muted">{j.sample_id ?? j.source_type}</span>
                  <span className="ml-auto text-xs text-muted">{fmtDate(j.created_at)}</span>
                </li>
              ))}
            </ul>
          )}
      </Card>
    </div>
  );
}
