import { parse as parseYaml } from "yaml";
import type { ImportFormat, ImportValidationError } from "./types";

export function clientSyntaxCheck(
  text: string,
  format: ImportFormat,
): ImportValidationError[] {
  if (!text.trim()) {
    // Empty editor is a normal state; show guidance in the UI, not a syntax error.
    return [];
  }

  if (format === "json") {
    try {
      JSON.parse(text);
      return [];
    } catch (e) {
      const err = e as SyntaxError & { lineNumber?: number; columnNumber?: number };
      const match = err.message.match(/position (\d+)/i);
      let line = 1;
      let column = 1;
      if (match) {
        const pos = Number(match[1]);
        const before = text.slice(0, pos);
        line = before.split("\n").length;
        column = (before.split("\n").pop()?.length ?? 0) + 1;
      }
      return [
        {
          code: "JSON_SYNTAX",
          line,
          column,
          message: err.message,
        },
      ];
    }
  }

  try {
    parseYaml(text);
    return [];
  } catch (e) {
    const err = e as Error & { linePos?: { line: number; col: number }[] };
    const pos = err.linePos?.[0];
    return [
      {
        code: "YAML_SYNTAX",
        line: pos ? pos.line : 1,
        column: pos ? pos.col : 1,
        message: err.message,
      },
    ];
  }
}
