import * as React from "react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "@/hooks/use-toast";
import {
  listAnomalyRules,
  getAnomalyRule,
  createAnomalyRule,
  updateAnomalyRule,
  deleteAnomalyRule,
  testAnomalyRule,
  runAnomalyRuleNow,
  getObservations,
  getLatestObservation,
  getAnomalySummary,
  type AnomalyRule,
  type AnomalyObservation,
  type AnomalyRuleCreate,
  type AnomalyRuleUpdate,
  type AnomalyStatus,
  type DatasourceType,
} from "@/lib/api-anomalies";
import { ApiError } from "@/lib/api";
import { useConnectionContext } from "@/contexts/ConnectionContext";
import { AnomalyRulesList } from "@/components/anomalies/AnomalyRulesList";
import { AnomalyRuleDetails } from "@/components/anomalies/AnomalyRuleDetails";
import { AnomalyRuleEditorModal } from "@/components/anomalies/AnomalyRuleEditorModal";
import { ObservationDetailsDrawer } from "@/components/anomalies/ObservationDetailsDrawer";
import { ObservationsTab } from "@/components/anomalies/ObservationsTab";
import { MultiConnectionSelector } from "@/components/app/MultiConnectionSelector";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { useAuth } from "@/contexts/AuthContext";
import { isTableAllowed } from "@/lib/auth-utils";
import { AlertCircle, RefreshCw } from "lucide-react";

export default function Anomalies() {
  const qc = useQueryClient();
  const { activeConnectionId, connections } = useConnectionContext();
  const { user, isSuperAdmin } = useAuth();

  const connectionIds = React.useMemo(() => {
    if (!activeConnectionId) return [];
    return Object.values(activeConnectionId).flat().filter(Boolean) as string[];
  }, [activeConnectionId]);

  const [selectedRuleId, setSelectedRuleId] = React.useState<string | null>(null);
  const [editorOpen, setEditorOpen] = React.useState(false);
  const [editorMode, setEditorMode] = React.useState<"create" | "edit">("create");
  const [editingRule, setEditingRule] = React.useState<AnomalyRule | null>(null);
  const [deleteConfirmOpen, setDeleteConfirmOpen] = React.useState(false);
  const [ruleToDelete, setRuleToDelete] = React.useState<{ id: string; datasource: DatasourceType } | null>(null);
  const [observationDrawerOpen, setObservationDrawerOpen] = React.useState(false);
  const [selectedObservation, setSelectedObservation] = React.useState<AnomalyObservation | null>(null);

  // Filters
  const [searchQuery, setSearchQuery] = React.useState("");
  const [statusFilter, setStatusFilter] = React.useState<AnomalyStatus | "ALL">("ALL");
  const [datasourceFilter, setDatasourceFilter] = React.useState<DatasourceType | "ALL">("ALL");
  const [trendDays, setTrendDays] = React.useState<7 | 21 | 30 | 90>(7);

  // Reset trend filter when switching rules
  React.useEffect(() => { setTrendDays(7); }, [selectedRuleId]);

  // Fetch rules (empty when no tested connection)
  const rulesQuery = useQuery({
    queryKey: ["anomaly-rules", datasourceFilter === "ALL" ? undefined : datasourceFilter, connectionIds],
    queryFn: () => listAnomalyRules(
      datasourceFilter === "ALL" ? undefined : datasourceFilter,
      connectionIds
    ),
    enabled: connectionIds.length > 0,
    staleTime: 300_000,
    gcTime: 600_000,
  });


  // Fetch selected rule details
  const selectedRuleQuery = useQuery({
    queryKey: ["anomaly-rule", selectedRuleId],
    queryFn: () => (selectedRuleId ? getAnomalyRule(selectedRuleId) : null),
    enabled: !!selectedRuleId,
  });

  // Fetch observations for selected rule (respects trendDays filter)
  const observationsQuery = useQuery({
    queryKey: ["anomaly-observations", selectedRuleId, trendDays],
    queryFn: () => (selectedRuleId ? getObservations(selectedRuleId, trendDays) : []),
    enabled: !!selectedRuleId,
    staleTime: 120_000,
    gcTime: 300_000,
  });


  // Fetch latest observation for selected rule (404 = no observations yet, treat as null)
  const latestObservationQuery = useQuery({
    queryKey: ["anomaly-latest", selectedRuleId],
    queryFn: async () => {
      if (!selectedRuleId) return null;
      try {
        return await getLatestObservation(selectedRuleId);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
    enabled: !!selectedRuleId,
    retry: (count, error) => !(error instanceof ApiError && error.status === 404) && count < 2,
    staleTime: 120_000,
    gcTime: 300_000,
  });


  // Fetch summary for latest observations map (empty when no tested connection)
  const summaryQuery = useQuery({
    queryKey: ["anomaly-summary", connectionIds],
    queryFn: () => getAnomalySummary(connectionIds),
    enabled: connectionIds.length > 0,
    staleTime: 300_000,
    gcTime: 600_000,
  });


  // Build latest observations map for list display
  const latestObservations = React.useMemo(() => {
    const map = new Map<string, { status: AnomalyStatus; value: number; ts: string | null }>();
    
    // Process summary data from backend
    if (summaryQuery.data) {
      summaryQuery.data.rules_summary.forEach((summary) => {
        map.set(summary.anomaly_rule_id, {
          status: summary.latest_status as AnomalyStatus,
          value: summary.latest_observed_value ?? 0,
          ts: summary.latest_ts || null,
        });
      });
    }

    // Finally, overwrite with selected rule's latest if available (most recent)
    if (selectedRuleId && latestObservationQuery.data) {
      map.set(selectedRuleId, {
        status: latestObservationQuery.data.status,
        value: latestObservationQuery.data.observed_value,
        ts: latestObservationQuery.data.execution_ts,
      });
    }
    return map;
  }, [rulesQuery.data, summaryQuery.data, selectedRuleId, latestObservationQuery.data]);

  // Create mutation
  const createMut = useMutation({
    mutationFn: (data: AnomalyRuleCreate) => createAnomalyRule(data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["anomaly-rules"] });
      qc.invalidateQueries({ queryKey: ["anomaly-summary"] });
      toast({ title: "Success", description: "Anomaly rule created" });
      setEditorOpen(false);
    },
    onError: (error: unknown) => {
      toast({
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to create rule",
        variant: "destructive",
      });
    },
  });

  // Update mutation
  const updateMut = useMutation({
    mutationFn: ({ id, data, datasource }: { id: string; data: AnomalyRuleUpdate; datasource?: DatasourceType }) =>
      updateAnomalyRule(id, data, datasource),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["anomaly-rules"] });
      qc.invalidateQueries({ queryKey: ["anomaly-summary"] });
      qc.invalidateQueries({ queryKey: ["anomaly-rule", selectedRuleId] });
      toast({ title: "Success", description: "Anomaly rule updated" });
      setEditorOpen(false);
    },
    onError: (error: unknown) => {
      toast({
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to update rule",
        variant: "destructive",
      });
    },
  });

  // Delete mutation
  const deleteMut = useMutation({
    mutationFn: ({ id, datasource }: { id: string; datasource: DatasourceType }) => deleteAnomalyRule(id, datasource),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["anomaly-rules"] });
      if (selectedRuleId === ruleToDelete?.id) {
        setSelectedRuleId(null);
      }
      toast({ title: "Success", description: "Anomaly rule deleted" });
      setDeleteConfirmOpen(false);
      setRuleToDelete(null);
    },
    onError: (error: unknown) => {
      toast({
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to delete rule",
        variant: "destructive",
      });
    },
  });

  // Run now mutation
  const runNowMut = useMutation({
    mutationFn: (id: string) => runAnomalyRuleNow(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["anomaly-observations", selectedRuleId] });
      qc.invalidateQueries({ queryKey: ["anomaly-latest", selectedRuleId] });
      qc.invalidateQueries({ queryKey: ["anomaly-rules"] });
      qc.invalidateQueries({ queryKey: ["anomaly-summary"] });
      toast({ title: "Success", description: "Rule executed successfully" });
    },
    onError: (error: unknown) => {
      toast({
        title: "Error",
        description: error instanceof Error ? error.message : "Failed to run rule",
        variant: "destructive",
      });
    },
  });

  // Test mutation
  const testMut = useMutation({
    mutationFn: ({ id, datasource }: { id: string; datasource?: DatasourceType }) => testAnomalyRule(id, datasource),
    onSuccess: (result) => {
      toast({
        title: "Test completed",
        description: `Observed: ${result.observed_value.toFixed(2)}, Status: ${result.status}`,
      });
    },
    onError: (error: unknown) => {
      toast({
        title: "Test failed",
        description: error instanceof Error ? error.message : "Failed to test rule",
        variant: "destructive",
      });
    },
  });

  const handleCreate = () => {
    setEditingRule(null);
    setEditorMode("create");
    setEditorOpen(true);
  };

  const handleEdit = () => {
    if (selectedRuleQuery.data) {
      setEditingRule(selectedRuleQuery.data);
      setEditorMode("edit");
      setEditorOpen(true);
    }
  };

  const handleDelete = () => {
    if (selectedRuleQuery.data) {
      setRuleToDelete({ id: selectedRuleQuery.data.anomaly_rule_id, datasource: selectedRuleQuery.data.datasource });
      setDeleteConfirmOpen(true);
    }
  };

  const handleSave = async (data: AnomalyRuleCreate | AnomalyRuleUpdate) => {
    if (editorMode === "create") {
      await createMut.mutateAsync(data as AnomalyRuleCreate);
    } else if (editingRule) {
      await updateMut.mutateAsync({
        id: editingRule.anomaly_rule_id,
        data: data as AnomalyRuleUpdate,
        datasource: editingRule.datasource,
      });
    }
  };

  const handleRunNow = () => {
    if (selectedRuleId) {
      runNowMut.mutate(selectedRuleId);
    }
  };

  const handleTest = async () => {
    if (selectedRuleQuery.data) {
      await testMut.mutateAsync({
        id: selectedRuleQuery.data.anomaly_rule_id,
        datasource: selectedRuleQuery.data.datasource,
      });
    }
  };

  const handleObservationClick = (obs: AnomalyObservation) => {
    setSelectedObservation(obs);
    setObservationDrawerOpen(true);
  };

  if (connectionIds.length === 0) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center bg-transparent gap-4 animate-in fade-in duration-700">
        <div className="p-8 bg-white rounded-3xl shadow-xl shadow-slate-200/40 border border-slate-100 flex flex-col items-center max-w-md text-center">
          <div className="h-16 w-16 bg-blue-50 rounded-2xl flex items-center justify-center mb-6">
            <AlertCircle className="h-8 w-8 text-blue-600" />
          </div>
          <h2 className="text-2xl font-black tracking-tight text-slate-900 mb-2">Anomalies Paused</h2>
          <p className="text-sm font-medium text-muted-foreground leading-relaxed whitespace-pre-line">
            Configure a connection in <Link to="/integrations" className="text-blue-600 underline underline-offset-4 font-bold">Integrations</Link> and select it from the header to monitor dataset shifts and unexpected patterns.
          </p>
          <div className="mt-8 flex items-center gap-2 text-[10px] font-black uppercase tracking-widest text-blue-600 bg-blue-50 px-3 py-1 rounded-full">
            <RefreshCw className="h-3 w-3" /> Awaiting Active Sync
          </div>
        </div>
      </div>
    );
  }

  return (
    <main className="h-full overflow-hidden">
      <div className="flex h-full flex-col">
        <Tabs defaultValue="rules" className="flex h-full flex-col">
          <div className="flex items-center justify-between border-b px-4 py-2">
            <TabsList className="bg-muted/50 border h-9 p-0.5">
              <TabsTrigger value="rules" className="h-8 rounded-sm data-[state=active]:bg-background data-[state=active]:shadow-sm">Anomaly Rules</TabsTrigger>
              <TabsTrigger value="observations" className="h-8 rounded-sm data-[state=active]:bg-background data-[state=active]:shadow-sm">Observations</TabsTrigger>
            </TabsList>
            <MultiConnectionSelector />
          </div>

          <TabsContent value="rules" className="flex-1 min-h-0 mt-0">
            <ResizablePanelGroup direction="horizontal" className="h-full">
              <ResizablePanel defaultSize={35} minSize={25} maxSize={50}>
                {(() => {
                  const rawRules = connectionIds.length > 0 ? (rulesQuery.data || []) : [];
                  const filteredRules = isSuperAdmin ? rawRules : rawRules.filter(r => {
                    const conn = connections.find(c => c.id === r.connection_id);
                    const connName = conn?.connection_name || r.connection_id;
                    return isTableAllowed(
                      {
                        allowedDatasources: user?.allowedDatasources || [],
                        allowedConnections: user?.allowedConnections || [],
                        allowedTables: user?.allowedTables || [],
                      },
                      r.datasource,
                      connName,
                      r.table_name,
                      r.connection_id,
                      isSuperAdmin,
                    );
                  });
                  return (
                    <AnomalyRulesList
                      rules={filteredRules}
                      isLoading={rulesQuery.isLoading && filteredRules.length === 0}
                      selectedRuleId={selectedRuleId}
                      onSelectRule={setSelectedRuleId}
                      onCreateRule={handleCreate}
                      searchQuery={searchQuery}
                      onSearchChange={setSearchQuery}
                      statusFilter={statusFilter}
                      onStatusFilterChange={setStatusFilter}
                      datasourceFilter={datasourceFilter}
                      onDatasourceFilterChange={setDatasourceFilter}
                      latestObservations={latestObservations}
                    />
                  );
                })()}
              </ResizablePanel>
              <ResizableHandle />
              <ResizablePanel defaultSize={65} minSize={50}>
                <AnomalyRuleDetails
                  rule={selectedRuleQuery.data || null}
                  latestObservation={latestObservationQuery.data || null}
                  observations={observationsQuery.data || []}
                  isLoading={observationsQuery.isLoading || latestObservationQuery.isLoading}
                  onRunNow={handleRunNow}
                  onTest={handleTest}
                  onEdit={handleEdit}
                  onDelete={handleDelete}
                  onObservationClick={handleObservationClick}
                  trendDays={trendDays}
                  onTrendDaysChange={setTrendDays}
                />
              </ResizablePanel>
            </ResizablePanelGroup>
          </TabsContent>

          <TabsContent value="observations" className="flex-1 min-h-0 mt-0">
            <ObservationsTab connectionIds={connectionIds} />
          </TabsContent>
        </Tabs>

        {/* Editor Modal */}
        <AnomalyRuleEditorModal
          open={editorOpen}
          onOpenChange={setEditorOpen}
          mode={editorMode}
          rule={editingRule}
          onSave={handleSave}
        />

        {/* Delete Confirmation */}
        <AlertDialog open={deleteConfirmOpen} onOpenChange={setDeleteConfirmOpen}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete Anomaly Rule?</AlertDialogTitle>
              <AlertDialogDescription>
                This will permanently delete the anomaly rule. This action cannot be undone.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                onClick={() => {
                  if (ruleToDelete) {
                    deleteMut.mutate(ruleToDelete);
                  }
                }}
                className="bg-red-600 hover:bg-red-700"
              >
                Delete
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>

        {/* Observation Details Drawer */}
        <ObservationDetailsDrawer
          observation={selectedObservation}
          open={observationDrawerOpen}
          onOpenChange={setObservationDrawerOpen}
          onRefresh={() => {
            qc.invalidateQueries({ queryKey: ["anomaly-observations", selectedRuleId] });
            qc.invalidateQueries({ queryKey: ["anomaly-latest", selectedRuleId] });
            qc.invalidateQueries({ queryKey: ["anomaly-rule", selectedRuleId] });
            qc.invalidateQueries({ queryKey: ["anomaly-training-preview", selectedRuleId] });
          }}
        />
      </div>
    </main>
  );
}
