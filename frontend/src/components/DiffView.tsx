import { lazy, Suspense } from "react";
import { Loading } from "./ui";

const Impl = lazy(() => import("./DiffViewImpl"));

export function DiffView(props: { original: string; modified: string; language: string; height?: string }) {
  return (
    <Suspense fallback={<Loading label="Loading diff editor…" />}>
      <Impl {...props} />
    </Suspense>
  );
}
