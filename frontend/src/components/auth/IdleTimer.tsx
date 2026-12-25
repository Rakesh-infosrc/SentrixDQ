import React, { useEffect, useRef, useCallback } from 'react';
import { useAuth } from '@/contexts/AuthContext';
import { getTokenExpiryMs } from '@/lib/auth-utils';
import { AUTH_DISABLED } from '@/lib/demo-config';

const IDLE_TIMEOUT_MS = 12 * 60 * 60 * 1000; // Aligned with backend (12 hours)
const ACTIVITY_EVENTS = ['mousedown', 'mousemove', 'keydown', 'scroll', 'touchstart'];
const STORAGE_KEY = 'last_activity_sync';

export const IdleTimer: React.FC = () => {
  const { logout, isAuthenticated, token } = useAuth();
  const idleTimerRef = useRef<NodeJS.Timeout | null>(null);
  const expiryTimerRef = useRef<NodeJS.Timeout | null>(null);
  
  const resetIdleTimer = useCallback((sync = true) => {
    if (AUTH_DISABLED) return;
    if (idleTimerRef.current) {
      clearTimeout(idleTimerRef.current);
    }
    
    idleTimerRef.current = setTimeout(() => {
      console.log(`User idle for ${IDLE_TIMEOUT_MS / 60000} minutes. Logging out.`);
      logout();
    }, IDLE_TIMEOUT_MS);

    if (sync) {
      console.debug("Activity detected: Resetting session timer");
      localStorage.setItem(STORAGE_KEY, Date.now().toString());
    }
  }, [logout]);

  // 1. Inactivity Monitoring
  useEffect(() => {
    if (AUTH_DISABLED || !isAuthenticated) return;

    resetIdleTimer(false);

    const handleActivity = () => {
      resetIdleTimer(true);
    };

    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === STORAGE_KEY) {
        resetIdleTimer(false);
      }
    };

    ACTIVITY_EVENTS.forEach(event => {
      window.addEventListener(event, handleActivity);
    });

    window.addEventListener('storage', handleStorageChange);

    return () => {
      if (idleTimerRef.current) clearTimeout(idleTimerRef.current);
      ACTIVITY_EVENTS.forEach(event => {
        window.removeEventListener(event, handleActivity);
      });
      window.removeEventListener('storage', handleStorageChange);
    };
  }, [isAuthenticated, resetIdleTimer]);

  // 2. Strict Token Expiry Monitoring (Proactive Logout)
  useEffect(() => {
    if (AUTH_DISABLED || !isAuthenticated || !token) {
      if (expiryTimerRef.current) clearTimeout(expiryTimerRef.current);
      return;
    }

    const expiryMs = getTokenExpiryMs(token);
    if (expiryMs !== null) {
      console.log(`Session will proactively expire in ${Math.round(expiryMs / 1000)} seconds.`);
      
      if (expiryTimerRef.current) clearTimeout(expiryTimerRef.current);
      
      // Auto-logout exactly when the token dies, regardless of mouse movement
      expiryTimerRef.current = setTimeout(() => {
        console.log('Token expired proactively. Redirecting to login.');
        logout(true); // Signal that this was an expiry event
      }, expiryMs);
    }

    return () => {
      if (expiryTimerRef.current) clearTimeout(expiryTimerRef.current);
    };
  }, [isAuthenticated, token, logout]);

  return null;
};
