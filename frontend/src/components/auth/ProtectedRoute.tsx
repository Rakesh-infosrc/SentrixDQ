import React from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '@/contexts/AuthContext';
import { AUTH_DISABLED, shouldSkipLocalAuth } from '@/lib/demo-config';

interface ProtectedRouteProps {
    requireAdmin?: boolean;
    requireSuperAdmin?: boolean;
}

const ProtectedRoute: React.FC<ProtectedRouteProps> = ({
    requireAdmin = false,
    requireSuperAdmin = false,
}) => {
    const { isAuthenticated, isAdmin, isSuperAdmin, isLoading, isWorkspaceNative, authError } = useAuth();
    const location = useLocation();
    const skipLocalAuth = shouldSkipLocalAuth(isWorkspaceNative);

    if (isLoading) {
        // Render a subtle loading state that doesn't block the entire screen if possible,
        // or just a themed background to prevent jarring white flashes.
        return (
            <div className="min-h-screen bg-slate-950 animate-pulse flex items-center justify-center">
                 <div className="h-8 w-8 rounded-full border-2 border-slate-800 border-t-blue-500 animate-spin" />
            </div>
        );
    }

    if (authError) {
        return (
            <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
                <div className="max-w-md w-full bg-white border border-slate-200 rounded-2xl shadow-lg p-7 text-center space-y-3">
                    <h1 className="text-lg font-bold text-slate-900">Permission Required</h1>
                    <p className="text-sm text-slate-600">{authError}</p>
                </div>
            </div>
        );
    }

    if (!skipLocalAuth && !isAuthenticated) {
        // Redirect to login but save the current location they were trying to go to
        return <Navigate to="/login" state={{ from: location }} replace />;
    }

    if (requireSuperAdmin && !isSuperAdmin) {
        return <Navigate to="/" replace />;
    }

    if (requireAdmin && !isAdmin) {
        return <Navigate to="/" replace />;
    }

    return <Outlet />;
};

export default ProtectedRoute;
