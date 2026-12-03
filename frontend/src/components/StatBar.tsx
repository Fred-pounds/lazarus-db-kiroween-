export interface Segment { label: string; value: number; color: string }

/** Stacked horizontal bar in SVG with a legend. Widths are proportional to the real counts. */
export function StatBar({ segments, ariaLabel }: { segments: Segment[]; ariaLabel: string }) {
  const total = segments.reduce((a, s) => a + s.value, 0);
  let x = 0;
  return (
    <div>
      <svg role="img" aria-label={ariaLabel} viewBox="0 0 1000 16" preserveAspectRatio="none"
        className="h-4 w-full overflow-hidden rounded bg-raised">
        {total > 0 && segments.map((s) => {
          const w = (s.value / total) * 1000;
          const rect = s.value > 0 ? <rect key={s.label} x={x} y={0} width={w} height={16} fill={s.color}><title>{`${s.label}: ${s.value}`}</title></rect> : null;
          x += w;
          return rect;
        })}
      </svg>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        {segments.map((s) => (
          <li key={s.label} className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2.5 rounded-sm" style={{ background: s.color }} />
            {s.label}: <span className="font-mono text-ink">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Horizontal histogram (CSS bars) of label -> count. */
export function Histogram({ data }: { data: Record<string, number> }) {
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  return (
    <ul className="space-y-1.5">
      {entries.map(([k, v]) => (
        <li key={k} className="grid grid-cols-[10rem_1fr_3rem] items-center gap-2 text-xs">
          <span className="truncate font-mono text-muted" title={k}>{k}</span>
          <span className="h-2 rounded bg-raised"><span className="block h-2 rounded bg-violet" style={{ width: `${(v / max) * 100}%` }} /></span>
          <span className="text-right font-mono text-ink">{v}</span>
        </li>
      ))}
    </ul>
  );
}
