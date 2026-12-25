import * as React from "react";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { Table, Hash, Columns } from "lucide-react";

type SuggestionType = "table" | "keyword" | "column";

interface Suggestion {
  type: SuggestionType;
  name: string;
  display: string;
}

interface SqlAutocompleteEditorProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  availableTables?: string[]; // List of table names (e.g., "catalog.schema.table")
  /** Column names for filter/row-condition mode */
  availableColumns?: string[];
  /** "sql" = full query (tables + keywords); "filter" = row condition (columns + filter keywords) */
  mode?: "sql" | "filter";
  className?: string;
  minHeight?: string;
  /** Hide hint text when true */
  hideHint?: boolean;
}

// SQL Keywords for autocomplete (full query)
const SQL_KEYWORDS = [
  "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "IN", "LIKE", "BETWEEN",
  "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "ON", "AS", "ORDER", "BY",
  "GROUP", "HAVING", "LIMIT", "OFFSET", "UNION", "INSERT", "UPDATE", "DELETE",
  "CREATE", "DROP", "ALTER", "TABLE", "INDEX", "VIEW", "DISTINCT", "COUNT",
  "SUM", "AVG", "MIN", "MAX", "CASE", "WHEN", "THEN", "ELSE", "END", "NULL",
  "IS", "EXISTS", "COALESCE", "CAST", "CONVERT", "DATE", "TIMESTAMP",
];

// Keywords/functions for row condition (filter) expressions
const FILTER_KEYWORDS = [
  "AND", "OR", "NOT", "IN", "LIKE", "BETWEEN", "IS", "NULL", "TRUE", "FALSE",
  "current_date()", "current_timestamp()", "current_date", "current_timestamp",
  "COALESCE", "CAST", "CONVERT", "DATE", "YEAR", "MONTH", "DAY",
];

export function SqlAutocompleteEditor({
  value,
  onChange,
  placeholder,
  availableTables = [],
  availableColumns = [],
  mode = "sql",
  className,
  minHeight = "120px",
  hideHint = false,
}: SqlAutocompleteEditorProps) {
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);
  const containerRef = React.useRef<HTMLDivElement>(null);
  const [suggestions, setSuggestions] = React.useState<Suggestion[]>([]);
  const [showSuggestions, setShowSuggestions] = React.useState(false);
  const [selectedIndex, setSelectedIndex] = React.useState(0);
  const [cursorPosition, setCursorPosition] = React.useState({ top: 0, left: 0 });
  
  // Debounce timer
  const debounceRef = React.useRef<NodeJS.Timeout | null>(null);

  // Get the current word being typed
  const getCurrentWord = React.useCallback((text: string, cursorPos: number) => {
    const beforeCursor = text.slice(0, cursorPos);
    
    // Find the start of the current word (stop at whitespace or operators)
    let start = cursorPos;
    while (start > 0 && /[a-zA-Z0-9_.()]/.test(beforeCursor[start - 1])) {
      start--;
    }
    
    return {
      word: beforeCursor.slice(start),
      start,
      beforeStart: beforeCursor.slice(0, start).trimEnd(),
    };
  }, []);

  // Check if we're in a table context (after FROM, JOIN, etc.)
  const isTableContext = React.useCallback((beforeStart: string) => {
    return /(?:FROM|JOIN|INTO|UPDATE|TABLE)\s*$/i.test(beforeStart);
  }, []);

  // Get matching suggestions (filter mode: columns + filter keywords; sql mode: tables + keywords)
  const getSuggestions = React.useCallback((word: string, inTableContext: boolean): Suggestion[] => {
    const wordLower = word.toLowerCase();
    const results: Suggestion[] = [];

    if (mode === "filter") {
      // Row condition: suggest columns first, then filter keywords/functions
      if (availableColumns.length > 0) {
        const matchingColumns = availableColumns
          .filter((c) => c.toLowerCase().includes(wordLower))
          .slice(0, 15)
          .map((c) => ({
            type: "column" as const,
            name: c,
            display: c,
          }));
        results.push(...matchingColumns);
      }
      const keywords = FILTER_KEYWORDS.filter(
        (kw) => kw.toLowerCase().replace(/[()]/g, "").startsWith(wordLower.replace(/[()]/g, ""))
      )
        .slice(0, 12)
        .map((kw) => ({
          type: "keyword" as const,
          name: kw,
          display: kw,
        }));
      results.push(...keywords);
      return results.slice(0, 20);
    }

    // SQL mode: tables + keywords
    if (inTableContext || word.includes(".")) {
      const matchingTables = availableTables
        .filter((t) => t.toLowerCase().includes(wordLower))
        .slice(0, 15)
        .map((t) => ({
          type: "table" as const,
          name: t,
          display: t,
        }));
      results.push(...matchingTables);
    }
    if (!word.includes(".")) {
      const matchingKeywords = SQL_KEYWORDS.filter((kw) => kw.toLowerCase().startsWith(wordLower))
        .slice(0, 10)
        .map((kw) => ({
          type: "keyword" as const,
          name: kw,
          display: kw,
        }));
      results.push(...matchingKeywords);
    }
    return results.slice(0, 20);
  }, [availableTables, availableColumns, mode]);

  // Handle input change
  const handleChange = React.useCallback((e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const newValue = e.target.value;
    const cursorPos = e.target.selectionStart;
    onChange(newValue);

    // Debounce suggestion updates
    if (debounceRef.current) {
      clearTimeout(debounceRef.current);
    }

    debounceRef.current = setTimeout(() => {
      const { word, beforeStart } = getCurrentWord(newValue, cursorPos);
      
      // Need at least 1 character to show suggestions
      if (word.length < 1) {
        setSuggestions([]);
        setShowSuggestions(false);
        return;
      }
      
      const inTableContext = isTableContext(beforeStart);
      const newSuggestions = getSuggestions(word, inTableContext);
      
      setSuggestions(newSuggestions);
      setShowSuggestions(newSuggestions.length > 0);
      setSelectedIndex(0);
    }, 100);
  }, [onChange, getCurrentWord, isTableContext, getSuggestions]);

  // Insert suggestion
  const insertSuggestion = React.useCallback((suggestion: Suggestion) => {
    if (!textareaRef.current) return;
    
    const cursorPos = textareaRef.current.selectionStart;
    const { word, start } = getCurrentWord(value, cursorPos);
    
    // Replace the current word with the suggestion
    const before = value.slice(0, start);
    const after = value.slice(cursorPos);
    const insertText = suggestion.name + " ";
    
    const newValue = before + insertText + after;
    onChange(newValue);
    
    // Set cursor position after inserted text
    const newCursorPos = start + insertText.length;
    setTimeout(() => {
      textareaRef.current?.setSelectionRange(newCursorPos, newCursorPos);
      textareaRef.current?.focus();
    }, 0);
    
    setShowSuggestions(false);
    setSuggestions([]);
  }, [value, onChange, getCurrentWord]);

  // Handle keyboard navigation
  const handleKeyDown = React.useCallback((e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (!showSuggestions || suggestions.length === 0) return;

    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setSelectedIndex((prev) => (prev + 1) % suggestions.length);
        break;
      case "ArrowUp":
        e.preventDefault();
        setSelectedIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length);
        break;
      case "Tab":
      case "Enter":
        if (suggestions[selectedIndex]) {
          e.preventDefault();
          insertSuggestion(suggestions[selectedIndex]);
        }
        break;
      case "Escape":
        e.preventDefault();
        setShowSuggestions(false);
        break;
    }
  }, [showSuggestions, suggestions, selectedIndex, insertSuggestion]);

  // Update cursor position for dropdown
  React.useEffect(() => {
    if (!textareaRef.current || !containerRef.current) return;
    
    const updatePosition = () => {
      const textarea = textareaRef.current!;
      const container = containerRef.current!;
      
      // Get textarea position relative to container
      const textareaRect = textarea.getBoundingClientRect();
      const containerRect = container.getBoundingClientRect();
      
      // Position dropdown below the textarea
      setCursorPosition({
        top: textareaRect.height + 4,
        left: 0,
      });
    };
    
    updatePosition();
  }, [value, showSuggestions]);

  // Close suggestions when clicking outside
  React.useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setShowSuggestions(false);
      }
    };
    
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  // Get icon for suggestion type
  const getIcon = (type: SuggestionType) => {
    switch (type) {
      case "table":
        return <Table className="h-3 w-3 text-blue-500" />;
      case "column":
        return <Columns className="h-3 w-3 text-green-600" />;
      case "keyword":
        return <Hash className="h-3 w-3 text-purple-500" />;
    }
  };

  return (
    <div ref={containerRef} className={cn("relative", className)}>
      <Textarea
        ref={textareaRef}
        value={value}
        onChange={handleChange}
        onKeyDown={handleKeyDown}
        placeholder={placeholder}
        className="font-mono text-sm"
        style={{ minHeight }}
      />
      
      {/* Suggestions dropdown */}
      {showSuggestions && suggestions.length > 0 && (
        <div
          className="absolute z-50 w-full max-h-48 overflow-auto rounded-md border bg-popover shadow-md"
          style={{ top: cursorPosition.top, left: cursorPosition.left }}
        >
          {suggestions.map((suggestion, index) => (
            <div
              key={`${suggestion.type}-${suggestion.name}`}
              className={cn(
                "flex items-center gap-2 px-3 py-1.5 cursor-pointer text-sm",
                index === selectedIndex && "bg-accent"
              )}
              onClick={() => insertSuggestion(suggestion)}
              onMouseEnter={() => setSelectedIndex(index)}
            >
              {getIcon(suggestion.type)}
              <span className="font-mono">{suggestion.display}</span>
              <span className="ml-auto text-xs text-muted-foreground capitalize">{suggestion.type}</span>
            </div>
          ))}
        </div>
      )}
      
      {/* Hint text */}
      {!hideHint && (
        <div className="mt-1 text-xs text-muted-foreground">
          {mode === "filter"
            ? `Type column names or filter keywords (e.g. and, or, current_date()). Use Tab/Enter to select, Esc to dismiss.${availableColumns.length > 0 ? ` (${availableColumns.length} columns)` : ""}`
            : `Type table names or SQL keywords. Use Tab/Enter to select, Esc to dismiss.${availableTables.length > 0 ? ` (${availableTables.length} tables available)` : ""}`}
        </div>
      )}
    </div>
  );
}
