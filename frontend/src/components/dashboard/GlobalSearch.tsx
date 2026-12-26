import * as React from "react";
import { Search, Loader2, Database, ExternalLink } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/lib/api";
import { useNavigate } from "react-router-dom";
import { SmartSearchMicroIcon } from "@/components/icons/CustomIcons";
import { DEMO_APP_ROUTES } from "@/lib/demo-config";

const ALLOWED_SEARCH_PREFIXES = [...DEMO_APP_ROUTES];

function isAllowedSearchUrl(url: string): boolean {
  if (!url || typeof url !== "string") return false;
  const path = url.split("?")[0];
  return ALLOWED_SEARCH_PREFIXES.some((p) => path === p || path.startsWith(`${p}/`));
}

export function GlobalSearch() {
    const [query, setQuery] = React.useState("");
    const [isOpen, setIsOpen] = React.useState(false);
    const [selectedIndex, setSelectedIndex] = React.useState(-1);
    const navigate = useNavigate();
    const containerRef = React.useRef<HTMLDivElement>(null);

    const { data, isLoading } = useQuery({
        queryKey: ["global-search", query],
        queryFn: async () => {
            if (!query || query.length < 2) return { results: [] };
            const resp = await apiGet<{ results?: Array<{ type: string; id: string; title: string; subtitle?: string; status?: string; url: string }> }>(
              `/search/global?query=${encodeURIComponent(query)}`,
            );
            const results = (resp.results ?? []).filter(
              (r) => r.type === "table" && isAllowedSearchUrl(r.url),
            );
            return { results };
        },
        enabled: query.length >= 2,
    });

    React.useEffect(() => {
        const handleClickOutside = (event: MouseEvent) => {
            if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
                setIsOpen(false);
            }
        };
        document.addEventListener("mousedown", handleClickOutside);
        return () => document.removeEventListener("mousedown", handleClickOutside);
    }, []);

    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (!isOpen || !data?.results) return;

        if (e.key === "ArrowDown") {
            e.preventDefault();
            setSelectedIndex((prev) => (prev + 1) % data.results.length);
        } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setSelectedIndex((prev) => (prev - 1 + data.results.length) % data.results.length);
        } else if (e.key === "Enter" && selectedIndex >= 0) {
            e.preventDefault();
            const res = data.results[selectedIndex];
            if (isAllowedSearchUrl(res.url)) {
              navigate(res.url);
              setIsOpen(false);
              setQuery("");
            }
        } else if (e.key === "Escape") {
            setIsOpen(false);
        }
    };

    const getTypeIcon = (type: string) => {
        switch (type) {
            case "table": return <Database className="h-4 w-4 text-sky-500" />;
            default: return <ExternalLink className="h-4 w-4 text-slate-400" />;
        }
    };

    return (
        <div className="relative w-full max-w-[420px]" ref={containerRef}>
            <div className="relative">
                <SmartSearchMicroIcon className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-sky-600" active={isOpen || query.length > 0} />
                <Input
                    placeholder="Search tables..."
                    className="h-9 rounded-full pl-9 pr-14 text-xs bg-slate-100/80 border border-slate-200/70 shadow-none focus-visible:ring-2 focus-visible:ring-sky-400/50 focus-visible:bg-white transition-all"
                    value={query}
                    onChange={(e) => {
                        setQuery(e.target.value);
                        setIsOpen(true);
                        setSelectedIndex(-1);
                    }}
                    onFocus={() => setIsOpen(true)}
                    onKeyDown={handleKeyDown}
                />
                <div className="absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1">
                    {isLoading && <Loader2 className="h-3 w-3 animate-spin text-muted-foreground" />}
                    <kbd className="hidden sm:inline-flex h-5 select-none items-center gap-1 rounded border bg-muted px-1.5 font-mono text-[10px] font-medium text-muted-foreground opacity-100">
                        <span className="text-xs">⌘</span>K
                    </kbd>
                </div>
            </div>

            {isOpen && query.length >= 2 && (
                <div className="absolute top-full left-0 right-0 mt-2 bg-white rounded-xl shadow-2xl border border-border/60 z-50 overflow-hidden animate-in fade-in slide-in-from-top-1 duration-200">
                    <div className="p-1 max-h-[380px] overflow-y-auto">
                        {isLoading ? (
                            <div className="py-8 text-center text-xs text-muted-foreground flex flex-col items-center gap-2">
                                <Loader2 className="h-5 w-5 animate-spin text-indigo-500" />
                                Searching tables...
                            </div>
                        ) : data?.results?.length === 0 ? (
                            <div className="py-8 text-center text-xs text-muted-foreground">
                                No tables found for "{query}"
                            </div>
                        ) : (
                            <>
                                {data?.results?.map((res: any, idx: number) => (
                                    <button
                                        key={res.type + res.id}
                                        className={cn(
                                            "w-full flex items-center gap-3 p-2 rounded-lg transition-colors text-left group",
                                            selectedIndex === idx ? "bg-indigo-50 border border-indigo-100" : "hover:bg-slate-50"
                                        )}
                                        onClick={() => {
                                            if (isAllowedSearchUrl(res.url)) {
                                              navigate(res.url);
                                              setIsOpen(false);
                                              setQuery("");
                                            }
                                        }}
                                        onMouseEnter={() => setSelectedIndex(idx)}
                                    >
                                        <div className="h-8 w-8 rounded-lg bg-slate-50 flex items-center justify-center shrink-0 border border-border/40">
                                            {getTypeIcon(res.type)}
                                        </div>
                                        <div className="flex-1 min-w-0">
                                            <div className="flex items-center gap-2">
                                                <span className="text-[12px] font-bold text-slate-700 truncate group-hover:text-indigo-600">{res.title}</span>
                                                <Badge variant="outline" className="text-[8px] h-4 px-1 font-black uppercase tracking-widest opacity-60">
                                                    {res.type}
                                                </Badge>
                                            </div>
                                            <div className="text-[10px] text-muted-foreground truncate">{res.subtitle}</div>
                                        </div>
                                        {res.status && (
                                            <Badge variant="outline" className="text-[8px] h-4 px-1 font-bold text-blue-600 border-blue-100 bg-blue-50">
                                                {res.status}
                                            </Badge>
                                        )}
                                    </button>
                                ))}
                            </>
                        )}
                    </div>
                </div>
            )}
        </div>
    );
}
