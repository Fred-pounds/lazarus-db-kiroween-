import { lazy, Suspense } from "react";
import { Loading } from "./ui";

const Impl = lazy(() => import("./CodeViewImpl"));

export function CodeView(props: { value: string; language: string; line?: number; height?: string }) {
  return (
    <Suspense fallback={<Loading label="Loading editor…" />}>
      <Impl {...props} />
    </Suspense>
  );
}
