import { useMemo } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import { enc } from "../api/client";
import type { ModernFile, ModernList, SourceFile, SourceList } from "../api/types";
import { DiffView } from "../components/DiffView";
import { languageFor } from "../components/monacoLang";
import { AiTag, Badge, EmptyState, Loading, PageHeader, Unavailable } from "../components/ui";

const sel = "w-full rounded border border-border bg-raised px-2 py-1 text-sm text-ink font-mono";
const base = (p: string) => p.split("/").pop() ?? p;

export function Compare() {
  const { id = "" } = useParams();
  const [sp, setSp] = useSearchParams();
  const legacy = useApi<SourceList>(`/jobs/${id}/source`);
  const modern = useApi<ModernList>(`/jobs/${id}/modern`);

  const variants = modern.data?.variants ?? [];
  const hasPair = variants.some((v) => v.id === "target") && variants.some((v) => v.id === "repaired");
  // `pair` is either "legacy:<variant>" or "target:repaired".
  const pair = sp.get("pair") ?? (sp.get("variant") ? `legacy:${sp.get("variant")}` : variants[0] ? `legacy:${variants[0].id}` : "");
  const [leftKind, rightKind] = pair.split(":");

  const leftFiles = leftKind === "legacy" ? (legacy.data?.files.map((f) => f.path) ?? [])
    : variants.find((v) => v.id === leftKind)?.files ?? [];
  const rightFiles = variants.find((v) => v.id === rightKind)?.files ?? [];

  // Default to a modern file that has a legacy counterpart (pricing.py <-> app/core/pricing.py), preferring code.
  const leftBases = new Set(leftFiles.map(base));
  const paired = rightFiles.filter((p) => leftBases.has(base(p)));
  const defaultRight = paired.find((p) => p.endsWith(".py") && base(p) !== "db.py" && base(p) !== "__init__.py")
    ?? paired[0] ?? rightFiles[0] ?? "";
  const rightPath = sp.get("modern") && rightFiles.includes(sp.get("modern")!) ? sp.get("modern")! : defaultRight;
  const leftParam = sp.get("legacy");
  const leftPath = leftParam && leftFiles.includes(leftParam) ? leftParam
    : leftFiles.find((p) => p === rightPath) ?? leftFiles.find((p) => base(p) === base(rightPath)) ?? leftFiles[0] ?? "";

  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    n.set(k, v);
    if (k === "pair") { n.delete("legacy"); n.delete("modern"); n.delete("variant"); }
    if (k === "modern") n.delete("legacy"); // re-pair by basename
    setSp(n, { replace: true });
  };


  const leftUrl = !leftPath ? null : leftKind === "legacy" ? `/jobs/${id}/source/${enc(leftPath)}` : `/jobs/${id}/modern/${leftKind}/${enc(leftPath)}`;
  const rightUrl = !rightPath ? null : `/jobs/${id}/modern/${rightKind}/${enc(rightPath)}`;
  const left = useApi<SourceFile | ModernFile>(leftUrl);
  const right = useApi<ModernFile>(rightUrl);

  const rightVariant = variants.find((v) => v.id === rightKind);
  const title = useMemo(() => (leftKind === "legacy" ? "Legacy" : variants.find((v) => v.id === leftKind)?.label ?? leftKind), [leftKind, variants]);

  return (
    <div className="flex h-full min-h-[32rem] flex-col">
      <PageHeader title="Source Comparison" subtitle="Legacy source (left) against a modern variant (right)."
        right={rightKind === "generated" ? <AiTag label="AI-generated code (right)" /> : undefined} />
      {modern.loading || legacy.loading ? <Loading /> : modern.error ? (
        <Unavailable error={modern.error} what="Modern variants" onRetry={modern.refetch}
          hint="No modern implementation has been recorded for this job (it is produced by synthesis or an approved verification target)." />
      ) : legacy.error ? <Unavailable error={legacy.error} what="Legacy source" onRetry={legacy.refetch} /> : variants.length === 0 ? (
        <EmptyState title="No modern variants" />
      ) : (
        <>
          <div className="mb-3 grid gap-3 md:grid-cols-3">
            <label className="text-xs text-muted">Comparison
              <select className={sel} value={pair} onChange={(e) => set("pair", e.target.value)}>
                {variants.map((v) => <option key={v.id} value={`legacy:${v.id}`}>Legacy ↔ {v.label}</option>)}
                {hasPair && <option value="target:repaired">Target ↔ Repaired</option>}
              </select></label>
            <label className="text-xs text-muted">{title} file
              <select className={sel} value={leftPath} onChange={(e) => set("legacy", e.target.value)}>
                {leftFiles.map((p) => <option key={p}>{p}</option>)}
              </select></label>
            <label className="text-xs text-muted">{rightVariant?.label ?? "Modern"} file
              <select className={sel} value={rightPath} onChange={(e) => set("modern", e.target.value)}>
                {rightFiles.map((p) => <option key={p}>{p}</option>)}
              </select></label>
          </div>
          {rightVariant?.description && <p className="mb-3 text-sm text-muted"><Badge>{rightVariant.id}</Badge> {rightVariant.description}</p>}
          <div className="min-h-[24rem] flex-1 overflow-hidden rounded-lg border border-border">
            {!leftUrl || !rightUrl ? <div className="p-4"><EmptyState title="Select files to compare" /></div>
              : left.loading || right.loading ? <Loading />
              : left.error ? <div className="p-4"><Unavailable error={left.error} what={`File ${leftPath}`} /></div>
              : right.error ? <div className="p-4"><Unavailable error={right.error} what={`File ${rightPath}`} /></div>
              : left.data && right.data && (
                <DiffView original={left.data.content} modified={right.data.content} language={languageFor(rightPath)} />
              )}
          </div>
        </>
      )}
    </div>
  );
}
