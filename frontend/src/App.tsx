import { Suspense, lazy } from "react";
import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import AppLayout from "@/components/app/AppLayout";
import { ConnectionProvider } from "@/contexts/ConnectionContext";
import { LakebaseBranchProvider } from "@/contexts/LakebaseBranchContext";
import { AuthProvider } from "@/contexts/AuthContext";
import { AICopilotProvider } from "@/contexts/AICopilotContext";
import ProtectedRoute from "@/components/auth/ProtectedRoute";
import { IdleTimer } from "@/components/auth/IdleTimer";
import { queryClient } from "@/lib/queryClient";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AUTH_DISABLED } from "@/lib/demo-config";
import { loadPersonalSettings } from "@/components/app/ProfileDialogs";

const Index = lazy(() => import("@/pages/Index"));
const TablesRules = lazy(() => import("@/pages/TablesRules"));
const Integrations = lazy(() => import("@/pages/Integrations"));
const AlertsCenter = lazy(() => import("@/pages/AlertsCenter"));
const GovernanceAccess = lazy(() => import("@/pages/GovernanceAccess"));
const Login = lazy(() => import("@/pages/Login"));
const NotFound = lazy(() => import("@/pages/NotFound"));

const RouteFallback = (
  <div className="flex min-h-[280px] items-center justify-center text-sm text-muted-foreground">
    Loading...
  </div>
);

const App = () => (
  <ErrorBoundary>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <IdleTimer />
        <ConnectionProvider>
          <LakebaseBranchProvider>
          <AICopilotProvider>
          <TooltipProvider>
            <Toaster />
            <Sonner />
            <BrowserRouter
              future={{
                v7_relativeSplatPath: true,
              }}
            >
              <Suspense fallback={RouteFallback}>
                <Routes>
                  <Route
                    path="/login"
                    element={AUTH_DISABLED ? <Navigate to="/dashboard" replace /> : <Login />}
                  />

                  <Route element={<ProtectedRoute />}>
                    <Route element={<AppLayout />}>
                      <Route path="/" element={<Navigate to={loadPersonalSettings().defaultLandingPage} replace />} />
                      <Route path="/dashboard" element={<Index />} />
                      <Route path="/tables" element={<TablesRules />} />
                      <Route path="/alerts" element={<AlertsCenter />} />
                      <Route path="/governance" element={<GovernanceAccess />} />
                      <Route path="/integrations" element={<Integrations />} />
                    </Route>
                  </Route>

                  <Route path="*" element={<NotFound />} />
                </Routes>
              </Suspense>
            </BrowserRouter>
          </TooltipProvider>
          </AICopilotProvider>
          </LakebaseBranchProvider>
        </ConnectionProvider>
      </AuthProvider>
    </QueryClientProvider>
  </ErrorBoundary>
);

export default App;
