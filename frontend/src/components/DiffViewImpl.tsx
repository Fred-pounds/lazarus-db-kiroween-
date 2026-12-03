import { DiffEditor } from "@monaco-editor/react";
import { useEffect, useRef } from "react";
import "./monacoSetup";

type DiffEditorInstance = { setModel: (model: null) => void };

export default function DiffViewImpl({ original, modified, language, height = "100%" }: {
  original: string; modified: string; language: string; height?: string;
}) {
  const editor = useRef<DiffEditorInstance | null>(null);
  // Release the models from the widget before the library disposes them; otherwise Monaco throws
  // "TextModel got disposed before DiffEditorWidget model got reset" when the view unmounts.
  useEffect(() => () => { try { editor.current?.setModel(null); } catch { /* already disposed */ } }, []);
  return (
    <DiffEditor
      height={height}
      theme="lazarus"
      language={language}
      original={original}
      modified={modified}
      onMount={(instance) => { editor.current = instance as unknown as DiffEditorInstance; }}
      options={{ readOnly: true, originalEditable: false, renderSideBySide: true, minimap: { enabled: false },
        scrollBeyondLastLine: false, fontSize: 13, automaticLayout: true }}
    />
  );
}
