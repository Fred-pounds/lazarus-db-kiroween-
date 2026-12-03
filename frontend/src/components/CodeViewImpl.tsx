import { useEffect, useRef } from "react";
import Editor from "@monaco-editor/react";
import { monaco } from "./monacoSetup";

export default function CodeViewImpl({ value, language, line, height = "100%" }: {
  value: string; language: string; line?: number; height?: string;
}) {
  const ed = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const deco = useRef<monaco.editor.IEditorDecorationsCollection | null>(null);

  const apply = () => {
    const e = ed.current;
    if (!e) return;
    deco.current?.clear();
    if (line && line > 0) {
      const l = Math.min(line, e.getModel()?.getLineCount() ?? line);
      deco.current = e.createDecorationsCollection([{
        range: new monaco.Range(l, 1, l, 1),
        options: { isWholeLine: true, className: "lz-line-highlight", linesDecorationsClassName: "lz-line-glyph" },
      }]);
      e.revealLineInCenter(l);
    }
  };

  useEffect(apply, [line, value]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Editor
      height={height}
      theme="lazarus"
      language={language}
      value={value}
      onMount={(e) => { ed.current = e; apply(); }}
      options={{ readOnly: true, minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 13,
        automaticLayout: true, renderLineHighlight: "none", domReadOnly: true }}
    />
  );
}
