// Bundles Monaco locally (no CDN) so the editor works offline.
// Only the core editor worker is wired up; language-service workers (ts/json/css/html) are not used.
import * as monaco from "monaco-editor/editor/editor.api";
// Only what the read-only views need (avoids bundling the ts/css/html/json language-service workers).
import "monaco-editor/editor/browser/widget/diffEditor/diffEditor.contribution";
import "monaco-editor/editor/contrib/find/browser/findController";
import "monaco-editor/editor/contrib/folding/browser/folding";
import "monaco-editor/editor/contrib/clipboard/browser/clipboard";
import "monaco-editor/editor/contrib/bracketMatching/browser/bracketMatching";
import "monaco-editor/editor/contrib/wordHighlighter/browser/wordHighlighter";
import "monaco-editor/editor/contrib/contextmenu/browser/contextmenu";
import "monaco-editor/editor/browser/coreCommands";
import "monaco-editor/editor/standalone/browser/quickAccess/standaloneGotoLineQuickAccess";
import "monaco-editor/languages/definitions/python/register";
import "monaco-editor/languages/definitions/sql/register";
import "monaco-editor/languages/definitions/markdown/register";
import "monaco-editor/languages/definitions/yaml/register";
import { loader } from "@monaco-editor/react";
import EditorWorker from "monaco-editor/editor/editor.worker?worker";

(self as unknown as { MonacoEnvironment: monaco.Environment }).MonacoEnvironment = {
  getWorker: () => new EditorWorker(),
};

monaco.editor.defineTheme("lazarus", {
  base: "vs-dark",
  inherit: true,
  rules: [],
  colors: {
    "editor.background": "#0a0a0f",
    "editorGutter.background": "#0a0a0f",
    "editor.lineHighlightBackground": "#12121a",
    "diffEditor.insertedTextBackground": "#10b9812a",
    "diffEditor.removedTextBackground": "#dc26262a",
  },
});

loader.config({ monaco });

export { monaco };
