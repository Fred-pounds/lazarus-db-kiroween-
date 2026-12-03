import type { PipelineStage } from "./api/types";

export const PIPELINE_STAGES: PipelineStage[] = [
  "QUEUED", "AUTOPSY", "EXTRACTING_DNA", "RECONSTRUCTING_SPECS", "SYNTHESIZING", "VERIFYING", "REPAIRING",
];

export const STAGE_LABEL: Record<string, string> = {
  QUEUED: "Queued",
  AUTOPSY: "Static Autopsy",
  EXTRACTING_DNA: "Software DNA Extraction",
  RECONSTRUCTING_SPECS: "Specification Reconstruction",
  SYNTHESIZING: "Modern Application Synthesis",
  VERIFYING: "Independent Verification",
  REPAIRING: "Counterexample-driven Repair",
  VERIFIED: "Verified",
  PARTIALLY_VERIFIED: "Partially Verified",
  FAILED: "Failed",
};

/** Backend timestamps are naive UTC (datetime.utcnow); treat missing zone as UTC. */
export function parseTs(ts: string): number {
  const hasZone = /[zZ]|[+-]\d{2}:?\d{2}$/.test(ts);
  return Date.parse(hasZone ? ts : ts + "Z");
}

export function fmtDuration(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
}

export function fmtDate(ts: string): string {
  const t = parseTs(ts);
  return Number.isFinite(t) ? new Date(t).toLocaleString() : ts;
}

export function shortId(id: string): string { return id.slice(0, 8); }

export function modeLabel(mode: string): "LIVE" | "DETERMINISTIC" | "REPLAY" | null {
  const m = mode.toLowerCase();
  if (m === "live") return "LIVE";
  if (m === "deterministic") return "DETERMINISTIC";
  if (m === "replay") return "REPLAY";
  return null;
}

export function sourceLink(jobId: string, path: string, line?: number): string {
  const q = new URLSearchParams({ path });
  if (line) q.set("line", String(line));
  return `/jobs/${jobId}/source?${q.toString()}`;
}

export function pretty(v: unknown): string {
  if (v === undefined) return "undefined";
  try { return JSON.stringify(v, null, 2); } catch { return String(v); }
}

export async function copyText(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true; } catch { return false; }
}
