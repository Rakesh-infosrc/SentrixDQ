import * as React from "react";
import { Input } from "@/components/ui/input";
import { Search } from "lucide-react";
import { FilterQuery, buildFilterString, parseFilterQuery } from "@/lib/filter-utils";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandItem, CommandList } from "@/components/ui/command";
import { useDebounce } from "@/hooks/use-debounce";

export type SmartSearchProps = {
  value: FilterQuery;
  onChange: (q: FilterQuery) => void;
  suggestions: {
    apps: string[];
    statuses: string[];
  };
};

const SUGGESTION_KEYS = ["app:", "severity:", "status:", "impact:"];
const SEVERITIES = ["HIGH", "MEDIUM", "LOW", "P1", "P2", "P3", "P4"];
const IMPACTS = ["kpi", "dashboard", "critical"];

export function SmartSearch({ value, onChange, suggestions }: SmartSearchProps) {
  const [open, setOpen] = React.useState(false);
  const [inputValue, setInputValue] = React.useState(() => buildFilterString(value));
  const inputRef = React.useRef<HTMLInputElement>(null);

  // Sync incoming value to local string if it changes externally
  React.useEffect(() => {
    setInputValue(buildFilterString(value));
  }, [value]);

  // Handle Ctrl+K
  React.useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    document.addEventListener("keydown", down);
    return () => document.removeEventListener("keydown", down);
  }, []);

  // Use debounce for free-text search parsing
  const debouncedInput = useDebounce(inputValue, 300);

  React.useEffect(() => {
    // When debounced input changes and the popover is NOT active, we can parse.
    // Wait, it's better to just parse it whenever it changes, but we want to avoid spamming the URL.
    // So we trigger onChange only when debouncedInput changes.
    const newQuery = parseFilterQuery(debouncedInput);
    if (JSON.stringify(newQuery) !== JSON.stringify(value)) {
       onChange(newQuery);
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedInput]); // Only run on debounced change

  // Determine what we are currently typing to show correct suggestions
  const cursorPosition = inputRef.current?.selectionStart || 0;
  const textBeforeCursor = inputValue.slice(0, cursorPosition);
  const currentWord = textBeforeCursor.split(/\s+/).pop() || "";

  let activeSuggestions: string[] = [];
  if (currentWord.includes(":")) {
    const [k, v] = currentWord.split(":");
    if (k === "app") activeSuggestions = suggestions.apps.filter(t => t.includes(v));
    else if (k === "severity") activeSuggestions = SEVERITIES.filter(t => t.toLowerCase().includes(v.toLowerCase()));
    else if (k === "status") activeSuggestions = suggestions.statuses.filter(t => t.toLowerCase().includes(v.toLowerCase()));
    else if (k === "impact") activeSuggestions = IMPACTS.filter(t => t.toLowerCase().includes(v.toLowerCase()));
  } else {
    activeSuggestions = SUGGESTION_KEYS.filter(k => k.includes(currentWord));
  }

  const handleSelect = (suggestion: string) => {
    // If suggesting a key, just replace the word
    let replacement = suggestion;
    if (!suggestion.endsWith(":")) {
      replacement = suggestion + " "; // Add space after value
    }
    
    const words = inputValue.slice(0, cursorPosition).split(/\s+/);
    words.pop(); // remove current word
    let prefix = words.join(" ");
    if (prefix) prefix += " ";
    
    // For values, we need to prefix the key
    if (!suggestion.endsWith(":") && currentWord.includes(":")) {
       const key = currentWord.split(":")[0];
       replacement = key + ":" + replacement;
    }

    const newValue = prefix + replacement + inputValue.slice(cursorPosition);
    setInputValue(newValue);
    
    // Restore focus and cursor position
    setTimeout(() => {
      if (inputRef.current) {
        inputRef.current.focus();
        const newPos = prefix.length + replacement.length;
        inputRef.current.setSelectionRange(newPos, newPos);
      }
    }, 0);
  };

  return (
    <Popover open={open && activeSuggestions.length > 0} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <div className="relative w-96 flex-shrink-0">
          <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input 
            ref={inputRef}
            placeholder="Smart Search (e.g. app:sales severity:high)..." 
            className="h-8 pl-8 pr-12 bg-white border-border/80 text-xs shadow-sm focus-visible:ring-1"
            value={inputValue}
            onChange={e => {
                setInputValue(e.target.value);
                setOpen(true);
            }}
            onFocus={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
            }}
          />
          <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1 opacity-50">
            <kbd className="pointer-events-none inline-flex h-5 select-none items-center gap-1 rounded border bg-muted px-1.5 font-mono text-[10px] font-medium text-muted-foreground">
              <span className="text-xs">⌘</span>K
            </kbd>
          </div>
        </div>
      </PopoverTrigger>
      <PopoverContent 
        className="w-96 p-0" 
        align="start" 
        onOpenAutoFocus={e => e.preventDefault()} // prevent popover from stealing focus
      >
        <Command>
          <CommandList>
            <CommandEmpty>No suggestions found.</CommandEmpty>
            <CommandGroup heading="Suggestions">
              {activeSuggestions.map((s) => (
                <CommandItem
                  key={s}
                  onSelect={() => handleSelect(s)}
                  className="cursor-pointer text-xs"
                >
                  {s}
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
