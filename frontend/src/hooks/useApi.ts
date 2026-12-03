import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api/client";

export interface ApiState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  refetch: () => void;
}

/** Fetch `path` (null = skip). Re-fetches when path changes or refetch() is called. */
export function useApi<T>(path: string | null): ApiState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState<boolean>(path !== null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (path === null) { setData(null); setError(null); setLoading(false); return; }
    const ctl = new AbortController();
    setLoading(true);
    setError(null);
    api.get<T>(path, ctl.signal)
      .then((d) => { setData(d); setLoading(false); })
      .catch((e: unknown) => {
        if ((e as Error).name === "AbortError") return;
        setData(null);
        setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
        setLoading(false);
      });
    return () => ctl.abort();
  }, [path, tick]);

  const refetch = useCallback(() => setTick((t) => t + 1), []);
  return { data, error, loading, refetch };
}
