import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Link } from "react-router-dom";
import type { ReactNode } from "react";

/** Generated specs carry machine-readable HTML comments. Show them as short annotations
 *  (the AI-generated notice must stay visible) instead of raw markup. */
export function readable(md: string): string {
  return md
    .replace(/<!--\s*(AI-generated[^]*?)-->/gi, (_, note: string) => `> ${note.trim().replace(/\s+/g, " ")}\n`)
    .replace(/\s*<!--\s*rule:\s*([A-Za-z0-9_-]+)\s*-->/g, " · rule `$1`")
    .replace(/\s*<!--\s*inference_basis:\s*([a-z_]+)\s*-->/g, (_, b: string) => ` · inferred from ${b.replace(/_/g, " ")}`)
    .replace(/<!--[^]*?-->/g, "");
}

/** Renders markdown; REQ-NNN tokens become links via `reqHref`. */
export function Markdown({ text, reqHref }: { text: string; reqHref?: (req: string) => string }) {
  const linkify = (children: ReactNode): ReactNode => {
    if (!reqHref) return children;
    const walk = (n: ReactNode): ReactNode => {
      if (typeof n !== "string") return n;
      const parts = n.split(/(REQ-\d+)/g);
      if (parts.length === 1) return n;
      return parts.map((p, i) =>
        /^REQ-\d+$/.test(p)
          ? <Link key={i} to={reqHref(p)} title="Show rules linked to this requirement"
              className="font-mono text-violet-text underline">{p}</Link>
          : p);
    };
    return Array.isArray(children) ? children.map((c, i) => <span key={i}>{walk(c)}</span>) : walk(children);
  };
  return (
    <div className="md text-sm text-ink">
      <ReactMarkdown remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p>{linkify(children)}</p>,
          li: ({ children }) => <li>{linkify(children)}</li>,
          td: ({ children }) => <td>{linkify(children)}</td>,
          code: ({ children, className }) => <code className={className}>{linkify(children)}</code>,
        }}>
        {readable(text)}
      </ReactMarkdown>
    </div>
  );
}
