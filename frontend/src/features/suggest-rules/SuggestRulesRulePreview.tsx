import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { Pencil, Trash2 } from "lucide-react";
import type { SuggestedRule } from "./types";
import { ruleDisplayName, rulePrimaryColumn } from "./schema-utils";

type Props = {
  rules: SuggestedRule[];
  expandedId: string | null;
  editIndex: number | null;
  editText: string;
  onExpand: (id: string | null) => void;
  onStartEdit: (index: number, rule: SuggestedRule) => void;
  onEditTextChange: (text: string) => void;
  onSaveEdit: () => void;
  onCancelEdit: () => void;
  onDelete: (index: number) => void;
};

export function SuggestRulesRulePreview({
  rules,
  expandedId,
  editIndex,
  editText,
  onExpand,
  onStartEdit,
  onEditTextChange,
  onSaveEdit,
  onCancelEdit,
  onDelete,
}: Props) {
  if (rules.length === 0) {
    return <div className="text-sm text-muted-foreground">No rules to preview.</div>;
  }

  return (
    <>
      <div className="grid grid-cols-[minmax(140px,1.2fr)_1fr_100px_80px] gap-2 rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground mb-2">
        <div>Rule name</div>
        <div>Column</div>
        <div>Status</div>
        <div className="text-right">Actions</div>
      </div>
      <ScrollArea className="h-[calc(100%-4px)] max-h-[420px]">
        <div className="space-y-2 pr-2">
          {rules.map((r, idx) => {
            const rid = String(r.rule_id ?? `Suggested-${idx + 1}`);
            const open = expandedId === rid;
            const status = r.schema_status === "matched" || !r.schema_status ? "matched" : r.schema_status;
            return (
              <Collapsible key={rid} open={open} onOpenChange={(o) => onExpand(o ? rid : null)}>
                <div className="rounded-md border bg-card overflow-hidden">
                  <div className="grid grid-cols-[minmax(140px,1.2fr)_1fr_100px_80px] gap-2 items-center px-3 py-2">
                    <span className="text-sm font-medium truncate" title={rid}>
                      {ruleDisplayName(r)}
                    </span>
                    <span className="text-xs text-muted-foreground truncate font-mono">
                      {rulePrimaryColumn(r)}
                    </span>
                    <Badge
                      variant={status === "matched" || status === "table_level" ? "default" : "destructive"}
                      className="text-[10px] w-fit capitalize"
                    >
                      {status === "table_level" ? "Table" : status}
                    </Badge>
                    <div className="flex items-center justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-8 px-2"
                        onClick={() => onStartEdit(idx, r)}
                      >
                        <Pencil className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-8 px-2 text-destructive"
                        onClick={() => onDelete(idx)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                  <CollapsibleContent>
                    <div className="border-t bg-muted/20 px-3 py-3">
                      <Textarea
                        className="min-h-[200px] font-mono text-xs"
                        value={open && editIndex === idx ? editText : JSON.stringify(r, null, 2)}
                        onChange={(e) => editIndex === idx && onEditTextChange(e.target.value)}
                        readOnly={editIndex !== idx}
                      />
                      {editIndex === idx && (
                        <div className="flex gap-2 mt-2">
                          <Button size="sm" onClick={onSaveEdit}>
                            Save
                          </Button>
                          <Button size="sm" variant="outline" onClick={onCancelEdit}>
                            Cancel
                          </Button>
                        </div>
                      )}
                    </div>
                  </CollapsibleContent>
                </div>
              </Collapsible>
            );
          })}
        </div>
      </ScrollArea>
    </>
  );
}
