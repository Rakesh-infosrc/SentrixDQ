import * as React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getLakebaseStatus,
  listLakebaseBranches,
  type LakebaseBranch,
  type LakebaseStatus,
} from "@/lib/api-lakebase";
import { useAuth } from "@/contexts/AuthContext";

const STORAGE_KEY = "sentrixdq_lakebase_branch";

interface LakebaseBranchContextValue {
  activeBranch: string;
  setActiveBranch: (branch: string) => void;
  branches: LakebaseBranch[];
  configured: boolean;
  status: LakebaseStatus | null;
  isLoading: boolean;
  refreshBranches: () => Promise<void>;
}

const LakebaseBranchContext = React.createContext<LakebaseBranchContextValue | null>(null);

export function LakebaseBranchProvider({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [activeBranch, setActiveBranchState] = React.useState<string>(() => {
    if (typeof window !== "undefined") {
      return window.localStorage.getItem(STORAGE_KEY) || "production";
    }
    return "production";
  });

  const branchesQuery = useQuery({
    queryKey: ["lakebase-branches"],
    queryFn: listLakebaseBranches,
    enabled: Boolean(user),
    staleTime: 30_000,
    retry: false,
  });

  const statusQuery = useQuery({
    queryKey: ["lakebase-status", activeBranch],
    queryFn: () => getLakebaseStatus(activeBranch),
    enabled: Boolean(user),
    staleTime: 30_000,
    retry: false,
  });

  const setActiveBranch = React.useCallback(
    (branch: string) => {
      const next = (branch || "production").trim().toLowerCase();
      if (typeof window !== "undefined") {
        window.localStorage.setItem(STORAGE_KEY, next);
      }
      setActiveBranchState(next);
      // Refresh branch-sensitive rule/action/status queries immediately
      void queryClient.invalidateQueries({ queryKey: ["lakebase-status"] });
      void queryClient.invalidateQueries({ queryKey: ["table-rules"] });
      void queryClient.invalidateQueries({ queryKey: ["actions"] });
      void queryClient.invalidateQueries({ queryKey: ["header_alert_events"] });
    },
    [queryClient],
  );

  const refreshBranches = React.useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["lakebase-branches"] }),
      queryClient.invalidateQueries({ queryKey: ["lakebase-status"] }),
    ]);
  }, [queryClient]);

  const value = React.useMemo<LakebaseBranchContextValue>(
    () => ({
      activeBranch,
      setActiveBranch,
      branches: branchesQuery.data?.branches ?? [],
      configured: Boolean(branchesQuery.data?.configured || statusQuery.data?.configured),
      status: statusQuery.data ?? null,
      isLoading: branchesQuery.isLoading,
      refreshBranches,
    }),
    [
      activeBranch,
      setActiveBranch,
      branchesQuery.data,
      branchesQuery.isLoading,
      statusQuery.data,
      refreshBranches,
    ],
  );

  return <LakebaseBranchContext.Provider value={value}>{children}</LakebaseBranchContext.Provider>;
}

export function useLakebaseBranch(): LakebaseBranchContextValue {
  const ctx = React.useContext(LakebaseBranchContext);
  if (!ctx) {
    return {
      activeBranch: "production",
      setActiveBranch: () => {},
      branches: [],
      configured: false,
      status: null,
      isLoading: false,
      refreshBranches: async () => {},
    };
  }
  return ctx;
}
