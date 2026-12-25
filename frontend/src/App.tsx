import { Toaster } from "@/components/ui/toaster";
import { Toaster as Sonner } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import AppLayout from "@/components/app/AppLayout";
import { ConnectionProvider } from "@/contexts/ConnectionContext";
import Index from "@/pages/Index";
import TablesRules from "@/pages/TablesRules";
import Integrations from "@/pages/Integrations";
import AlertsCenter from "@/pages/AlertsCenter";
import Login from "@/pages/Login";
import NotFound from "@/pages/NotFound";
import { AuthProvider } from "@/contexts/AuthContext";
import { AICopilotProvider } from "@/contexts/AICopilotContext";
import ProtectedRoute from "@/components/auth/ProtectedRoute";
import { IdleTimer } from "@/components/auth/IdleTimer";
import { queryClient } from "@/lib/queryClient";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AUTH_DISABLED } from "@/lib/demo-config";

const App = () => (
  <ErrorBoundary>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <IdleTimer />
        <ConnectionProvider>
          <AICopilotProvider>
          <TooltipProvider>
            <Toaster />
            <Sonner />
            <BrowserRouter
              future={{
                v7_relativeSplatPath: true,
              }}
            >
              <Routes>
                <Route
                  path="/login"
                  element={AUTH_DISABLED ? <Navigate to="/dashboard" replace /> : <Login />}
                />

                <Route element={<ProtectedRoute />}>
                  <Route element={<AppLayout />}>
                    <Route path="/" element={<Navigate to="/dashboard" replace />} />
                    <Route path="/dashboard" element={<Index />} />
                    <Route path="/tables" element={<TablesRules />} />
                    <Route path="/alerts" element={<AlertsCenter />} />
                    <Route path="/integrations" element={<Integrations />} />
                  </Route>
                </Route>

                <Route path="*" element={<NotFound />} />
              </Routes>
            </BrowserRouter>
          </TooltipProvider>
          </AICopilotProvider>
        </ConnectionProvider>
      </AuthProvider>
    </QueryClientProvider>
  </ErrorBoundary>
);

export default App;
