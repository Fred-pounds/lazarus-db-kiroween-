import { useState, type ReactNode } from "react";
import { AlertTriangle, Check, Copy, Info, Loader2, Sparkles } from "lucide-react";
import { ApiError } from "../api/client";
import { copyText } from "../lib";

export type Tone = "neutral" | "emerald" | "amber" | "crimson" | "violet";

const toneCls: Record<Tone, string> = {
  neutral: "bg-raised text-ink border-border",
  emerald: "bg-emerald/15 text-emerald-text border-emerald/40",
  amber: "bg-amber/15 text-amber-text border-amber/40",
  crimson: "bg-crimson/15 text-crimson-text border-crimson/40",
  violet: "bg-violet/20 text-violet-text border-violet/40",
};

export function Badge({ tone = "neutral", children, title, mono }: {
  tone?: Tone; children: ReactNode; title?: string; mono?: boolean;
}) {
  return (
    <span title={title}
      className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${toneCls[tone]} ${mono ? "font-mono" : ""}`}>
      {children}
    </span>
  );
}

export function AiTag({ label = "AI-generated" }: { label?: string }) {
  return (
    <Badge tone="violet" title="Produced by an LLM from untrusted source. Review before relying on it.">
      <Sparkles size={12} aria-hidden /> {label}
    </Badge>
  );
}

export function Card({ title, actions, children, className = "" }: {
  title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={`rounded-lg border border-border bg-surface ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-2.5">
          <h2 className="text-sm font-semibold text-ink">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold text-ink">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-muted">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 py-8 text-sm text-muted">
      <Loader2 size={16} className="animate-spin" aria-hidden /> {label}
    </div>
  );
}

export function EmptyState({ title, children, tone = "neutral" }: {
  title: string; children?: ReactNode; tone?: "neutral" | "amber";
}) {
  return (
    <div className={`rounded-lg border border-dashed px-5 py-8 text-center ${tone === "amber" ? "border-amber/40" : "border-border"}`}>
      <Info size={20} className="mx-auto mb-2 text-muted" aria-hidden />
      <p className="text-sm font-medium text-ink">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-xl text-sm text-muted">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, what, onRetry }: { error: ApiError | Error; what: string; onRetry?: () => void }) {
  const status = error instanceof ApiError ? error.status : 0;
  return (
    <div role="alert" className="rounded-lg border border-crimson/40 bg-crimson/10 px-5 py-4">
      <div className="flex items-start gap-3">
        <AlertTriangle size={18} className="mt-0.5 shrink-0 text-crimson-text" aria-hidden />
        <div className="min-w-0 text-sm">
          <p className="font-medium text-crimson-text">
            Could not load {what}{status ? ` (HTTP ${status})` : ""}
          </p>
          <p className="mt-1 break-words text-ink">{error.message}</p>
          {error instanceof ApiError && error.detail && <p className="mt-1 break-words text-muted">{error.detail}</p>}
          {onRetry && (
            <button onClick={onRetry} className="mt-2 rounded border border-border px-2 py-1 text-xs text-ink hover:bg-raised">
              Retry
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

/** Shows an empty-state for 404/409/422 (artifact absent) and ErrorState otherwise. */
export function Unavailable({ error, what, hint, onRetry }: {
  error: ApiError | Error; what: string; hint?: ReactNode; onRetry?: () => void;
}) {
  if (error instanceof ApiError && [404, 409, 422].includes(error.status)) {
    return (
      <EmptyState title={`${what} not available`} tone="amber">
        <p>{error.message}</p>
        {hint && <p className="mt-2">{hint}</p>}
      </EmptyState>
    );
  }
  return <ErrorState error={error} what={what} onRetry={onRetry} />;
}

export function CopyButton({ text, label = "Copy", className = "" }: { text: string; label?: string; className?: string }) {
  const [ok, setOk] = useState<boolean | null>(null);
  return (
    <button
      type="button"
      aria-label={label}
      onClick={async () => { setOk(await copyText(text)); setTimeout(() => setOk(null), 1500); }}
      className={`inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-xs text-ink hover:bg-raised ${className}`}>
      {ok ? <Check size={12} aria-hidden /> : <Copy size={12} aria-hidden />}
      {ok === false ? "Copy failed" : ok ? "Copied" : label}
    </button>
  );
}

export function Mono({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`font-mono text-[0.85em] ${className}`}>{children}</span>;
}

export function Pre({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <pre tabIndex={0} className={`overflow-x-auto rounded border border-border bg-obsidian p-2.5 font-mono text-xs leading-relaxed text-ink ${className}`}>
      {children}
    </pre>
  );
}

export function List({ items, empty }: { items: string[] | undefined; empty?: string }) {
  if (!items || items.length === 0) return <p className="text-xs text-muted">{empty ?? "None recorded"}</p>;
  return (
    <ul className="list-disc space-y-0.5 pl-5 text-sm text-ink">
      {items.map((s, i) => <li key={i}>{s}</li>)}
    </ul>
  );
}

export const th = "px-3 py-2 text-left text-xs font-medium uppercase tracking-wide text-muted";
export const td = "px-3 py-2 align-top text-sm";

export const sevTone: Record<string, Tone> = {
  CRITICAL: "crimson", HIGH: "crimson", MEDIUM: "amber", LOW: "neutral", INFO: "neutral",
};
export const confTone: Record<string, Tone> = { HIGH: "emerald", MEDIUM: "amber", LOW: "crimson" };
export const verifTone: Record<string, Tone> = {
  VERIFIED: "emerald", DIVERGENT: "crimson", INCONCLUSIVE: "amber", PENDING: "neutral",
};
