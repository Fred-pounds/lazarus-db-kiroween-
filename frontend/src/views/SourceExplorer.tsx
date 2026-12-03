import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { File as FileIcon, Folder } from "lucide-react";
import { useApi } from "../hooks/useApi";
import { enc } from "../api/client";
import type { SourceFile, SourceList } from "../api/types";
import { CodeView } from "../components/CodeView";
import { languageFor } from "../components/monacoLang";
import { Loading, PageHeader, Unavailable, Card, EmptyState } from "../components/ui";
import { sourceLink } from "../lib";

interface Node { name: string; path?: string; children: Map<string, Node> }

function buildTree(paths: string[]): Node {
  const root: Node = { name: "", children: new Map() };
  for (const p of paths) {
    let n = root;
    p.split("/").forEach((seg, i, arr) => {
      if (!n.children.has(seg)) n.children.set(seg, { name: seg, children: new Map() });
      n = n.children.get(seg)!;
      if (i === arr.length - 1) n.path = p;
    });
  }
  return root;
}

function Tree({ node, depth, jobId, active }: { node: Node; depth: number; jobId: string; active: string | null }) {
  const items = [...node.children.values()].sort((a, b) =>
    Number(b.children.size > 0 && !b.path) - Number(a.children.size > 0 && !a.path) || a.name.localeCompare(b.name));
  return (
    <ul>
      {items.map((c) => (
        <li key={c.name}>
          {c.path ? (
            <Link to={sourceLink(jobId, c.path)} style={{ paddingLeft: 8 + depth * 14 }}
              aria-current={active === c.path ? "page" : undefined}
              className={`flex items-center gap-1.5 rounded py-1 pr-2 font-mono text-xs ${
                active === c.path ? "bg-raised text-ink" : "text-muted hover:bg-raised hover:text-ink"}`}>
              <FileIcon size={12} aria-hidden /> {c.name}
            </Link>
          ) : (
            <>
              <div style={{ paddingLeft: 8 + depth * 14 }} className="flex items-center gap-1.5 py-1 font-mono text-xs text-ink">
                <Folder size={12} aria-hidden /> {c.name}
              </div>
              <Tree node={c} depth={depth + 1} jobId={jobId} active={active} />
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

export function SourceExplorer() {
  const { id = "" } = useParams();
  const [sp] = useSearchParams();
  const path = sp.get("path");
  const lineRaw = Number(sp.get("line"));
  const line = Number.isInteger(lineRaw) && lineRaw > 0 ? lineRaw : undefined;

  const list = useApi<SourceList>(`/jobs/${id}/source`);
  const file = useApi<SourceFile>(path ? `/jobs/${id}/source/${enc(path)}` : null);
  const tree = useMemo(() => buildTree((list.data?.files ?? []).map((f) => f.path)), [list.data]);

  return (
    <div className="flex h-full min-h-[28rem] flex-col">
      <PageHeader title="Source Explorer" subtitle="Read-only view of the legacy source as ingested." />
      {list.loading ? <Loading /> : list.error ? <Unavailable error={list.error} what="Source files" onRetry={list.refetch} /> : (
        <div className="grid min-h-0 flex-1 gap-4 md:grid-cols-[16rem_1fr]">
          <Card title={`Files (${list.data?.file_count ?? 0})`} className="overflow-y-auto">
            {(list.data?.files.length ?? 0) === 0
              ? <p className="text-sm text-muted">No files recorded.</p>
              : <Tree node={tree} depth={0} jobId={id} active={path} />}
          </Card>
          <section className="flex min-h-[24rem] min-w-0 flex-col overflow-hidden rounded-lg border border-border bg-surface">
            {!path ? <div className="p-4"><EmptyState title="Select a file">Choose a file from the tree to view its content.</EmptyState></div>
              : file.loading ? <Loading /> : file.error ? <div className="p-4"><Unavailable error={file.error} what={`File ${path}`} onRetry={file.refetch} /></div> : file.data && (
                <>
                  <div className="flex items-center gap-3 border-b border-border px-3 py-2 text-xs">
                    <span className="font-mono text-ink">{file.data.path}</span>
                    <span className="text-muted">{file.data.language ?? "unknown language"} · {file.data.size_bytes} bytes</span>
                    {line && <span className="text-violet-text">line {line}</span>}
                  </div>
                  <div className="min-h-0 flex-1">
                    <CodeView value={file.data.content} language={languageFor(file.data.path, file.data.language)} line={line} />
                  </div>
                </>
              )}
          </section>
        </div>
      )}
    </div>
  );
}
