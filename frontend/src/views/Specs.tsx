import { useState } from "react";
import { useParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { SpecArtifacts } from "../api/types";
import { AiTag, Card, Loading, PageHeader, Unavailable } from "../components/ui";
import { Markdown } from "../components/Markdown";
import { ApiError } from "../api/client";

const TABS = [
  { key: "requirements_md", label: "requirements.md" },
  { key: "design_md", label: "design.md" },
  { key: "tasks_md", label: "tasks.md" },
] as const;

export function Specs() {
  const { id = "" } = useParams();
  const r = useApi<SpecArtifacts>(`/jobs/${id}/specs`);
  const [tab, setTab] = useState<(typeof TABS)[number]["key"]>("requirements_md");

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader title="Specification Viewer"
        subtitle="Reverse-engineered specifications. Requirement IDs link to the business rules that reference them."
        right={r.data ? <AiTag label={`AI-generated · ${r.data.generation_model}`} /> : undefined} />
      {r.loading ? <Loading /> : r.error ? (
        <Unavailable error={r.error} what="Specifications" onRetry={r.refetch}
          hint={r.error instanceof ApiError && r.error.status === 404
            ? "Specification reconstruction was not performed for this job (it requires AI-assisted stages)." : undefined} />
      ) : r.data && (
        <>
          <div role="tablist" aria-label="Specification documents" className="mb-3 flex gap-1 border-b border-border">
            {TABS.map((t) => (
              <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                className={`-mb-px border-b-2 px-3 py-2 font-mono text-sm ${tab === t.key ? "border-violet text-ink" : "border-transparent text-muted hover:text-ink"}`}>
                {t.label}
              </button>
            ))}
          </div>
          <Card>
            {r.data[tab].trim() === "" ? <p className="text-sm text-muted">This document is empty.</p> : (
              <Markdown text={r.data[tab]} reqHref={(req) => `/jobs/${id}/dna?req=${encodeURIComponent(req)}`} />
            )}
          </Card>
        </>
      )}
    </div>
  );
}
