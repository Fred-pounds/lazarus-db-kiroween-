// Kept separate from monacoSetup so the main bundle does not import monaco-editor.
export function languageFor(path: string, hint?: string | null): string {
  const ext = path.split(".").pop()?.toLowerCase();
  if (ext === "py") return "python";
  if (ext === "sql") return "sql";
  if (ext === "md") return "markdown";
  if (ext === "json") return "json";
  if (ext === "yml" || ext === "yaml") return "yaml";
  if (ext === "ini" || ext === "toml") return "ini";
  if (hint && /python/i.test(hint)) return "python";
  if (hint && /sql/i.test(hint)) return "sql";
  return "plaintext";
}
