export class ApiError extends Error {
  status: number;
  code?: string;
  detail?: string;
  constructor(status: number, message: string, code?: string, detail?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

/** Extract a readable message from FastAPI error bodies ({detail: {message}} | {detail: "str"} | {detail: [..]}). */
function parseError(status: number, statusText: string, body: unknown): ApiError {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return new ApiError(status, d);
  if (Array.isArray(d)) {
    const msg = d.map((e) => (e as { msg?: string }).msg ?? JSON.stringify(e)).join("; ");
    return new ApiError(status, msg || statusText);
  }
  if (d && typeof d === "object") {
    const o = d as { code?: string; message?: string; detail?: string };
    return new ApiError(status, o.message ?? statusText, o.code, o.detail ?? undefined);
  }
  return new ApiError(status, `${status} ${statusText}`.trim());
}

async function request<T>(url: string, init?: RequestInit, signal?: AbortSignal): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, { ...init, signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "Cannot reach the backend. Is the API server running?");
  }
  if (!res.ok) {
    let body: unknown = null;
    try { body = await res.json(); } catch { /* non-JSON error body */ }
    throw parseError(res.status, res.statusText, body);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string, signal?: AbortSignal) => request<T>(path, undefined, signal),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  upload: <T>(path: string, form: FormData) => request<T>(path, { method: "POST", body: form }),
};

export const enc = (p: string) => p.split("/").map(encodeURIComponent).join("/");
