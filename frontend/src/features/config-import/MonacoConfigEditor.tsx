import * as React from "react";
import Editor, { type Monaco } from "@monaco-editor/react";
import type { editor as MonacoEditor } from "monaco-editor";
import type { ImportFormat, ImportValidationError } from "./types";

type Props = {
  value: string;
  onChange: (value: string) => void;
  format: ImportFormat;
  errors?: ImportValidationError[];
  readOnly?: boolean;
  className?: string;
  onEditorMount?: (editor: MonacoEditor.IStandaloneCodeEditor) => void;
};

export function MonacoConfigEditor({
  value,
  onChange,
  format,
  errors = [],
  readOnly = false,
  className,
  onEditorMount,
}: Props) {
  const editorRef = React.useRef<MonacoEditor.IStandaloneCodeEditor | null>(null);
  const monacoRef = React.useRef<Monaco | null>(null);

  const language = format === "json" ? "json" : "yaml";

  React.useEffect(() => {
    const ed = editorRef.current;
    const monaco = monacoRef.current;
    if (!ed || !monaco) return;

    const model = ed.getModel();
    if (!model) return;

    const markers: MonacoEditor.IMarkerData[] = errors
      .filter((e) => e.line != null)
      .map((e) => ({
        severity: monaco.MarkerSeverity.Error,
        message: e.message,
        startLineNumber: e.line ?? 1,
        startColumn: e.column ?? 1,
        endLineNumber: e.line ?? 1,
        endColumn: (e.column ?? 1) + 1,
      }));

    monaco.editor.setModelMarkers(model, "config-import", markers);
  }, [errors]);

  return (
    <div className={className ?? "min-h-[320px] rounded-md border overflow-hidden"}>
      <Editor
        height="320px"
        language={language}
        value={value}
        onChange={(v) => onChange(v ?? "")}
        theme="vs-dark"
        options={{
          readOnly,
          minimap: { enabled: false },
          fontSize: 13,
          lineNumbers: "on",
          folding: true,
          wordWrap: "on",
          scrollBeyondLastLine: false,
          automaticLayout: true,
          tabSize: 2,
        }}
        onMount={(editor, monaco) => {
          editorRef.current = editor;
          monacoRef.current = monaco;
          onEditorMount?.(editor);
        }}
      />
    </div>
  );
}
