import { Badge, type Tone } from "./ui";
import { modeLabel } from "../lib";

const INFO: Record<string, { tone: Tone; text: string }> = {
  LIVE: { tone: "violet", text: "AI-assisted stages run against the configured provider" },
  DETERMINISTIC: { tone: "emerald", text: "No AI calls; static analysis plus real sandboxed verification of an approved target" },
  REPLAY: { tone: "amber", text: "Recorded replay of a previous run; nothing is executed" },
};

export function ModeBadge({ mode }: { mode: string }) {
  const label = modeLabel(mode);
  if (!label) return <Badge title="Unrecognised execution mode">{mode.toUpperCase()}</Badge>;
  const info = INFO[label];
  return <Badge tone={info.tone} title={info.text}>{label}</Badge>;
}

export const modeExplanation = (label: string): string => INFO[label]?.text ?? "";
