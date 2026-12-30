import type { ComponentType } from "react";
import { NavLink } from "@/components/NavLink";
import {
  Sidebar,
  SidebarContent,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarHeader,
  SidebarFooter,
  useSidebar,
} from "@/components/ui/sidebar";
import { ChevronLeft, LogOut, ShieldCheck } from "lucide-react";
import { SentrixLogo } from "@/components/icons/SentrixLogo";
import { useLocation, useNavigate } from "react-router-dom";
import { cn } from "@/lib/utils";
import { getUserDisplayName, useAuth } from "@/contexts/AuthContext";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";

function MultiColorBarChartIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M3 3v18h18"
        stroke="#64748B"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <rect x="7" y="11" width="3" height="7" rx="1" fill="#3B82F6" />
      <rect x="12" y="6" width="3" height="12" rx="1" fill="#22C55E" />
      <rect x="17" y="9" width="3" height="9" rx="1" fill="#F59E0B" />
    </svg>
  );
}

function GrassGreenCatalogIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <ellipse cx="12" cy="5" rx="9" ry="3" fill="rgba(22, 163, 74, 0.14)" stroke="#16A34A" strokeWidth="2" />
      <path d="M3 5v14a9 3 0 0 0 18 0V5" stroke="#16A34A" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M3 12a9 3 0 0 0 18 0" stroke="#16A34A" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function RedAlertsIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"
        fill="rgba(239, 68, 68, 0.14)"
        stroke="#EF4444"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M10.3 21a1.94 1.94 0 0 0 3.4 0"
        stroke="#EF4444"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function GoldIntegrationsIcon({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M9 17H7A5 5 0 0 1 7 7h2"
        stroke="#EAB308"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M15 7h2a5 5 0 1 1 0 10h-2"
        stroke="#EAB308"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <line x1="8" y1="12" x2="16" y2="12" stroke="#EAB308" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

type NavItem = {
  title: string;
  url: string;
  icon: ComponentType<{ className?: string }>;
};

const menuGroups: { label: string; items: NavItem[] }[] = [
  {
    label: "Platform",
    items: [
      {
        title: "Dashboard",
        url: "/dashboard",
        icon: MultiColorBarChartIcon,
      },
      {
        title: "Asset Catalog",
        url: "/tables",
        icon: GrassGreenCatalogIcon,
      },
      {
        title: "Alerts & Gates",
        url: "/alerts",
        icon: RedAlertsIcon,
      },
      {
        title: "Integrations",
        url: "/integrations",
        icon: GoldIntegrationsIcon,
      },
      {
        title: "Governance & RBAC",
        url: "/governance",
        icon: ({ className }: { className?: string }) => (
          <ShieldCheck className={cn("text-indigo-600", className)} />
        ),
      },
    ],
  },
];

export function AppSidebar() {
  const sidebar = useSidebar();
  const state = sidebar?.state || "expanded";
  const toggleSidebar = sidebar?.toggleSidebar || (() => {});

  const collapsed = state === "collapsed";
  const location = useLocation();
  const navigate = useNavigate();
  const currentPath = location.pathname;
  const { user, logout } = useAuth();
  const navGroups = menuGroups;

  return (
    <Sidebar collapsible="icon" variant="sidebar" className="border-r border-slate-200/70 bg-white/90 backdrop-blur-xl">
      <SidebarHeader
        className={cn(
          "h-14 flex flex-row items-center border-b border-slate-100/80",
          collapsed ? "justify-center px-0" : "justify-between px-4 py-0",
        )}
      >
        <div
          className={cn("flex items-center cursor-pointer group overflow-hidden", collapsed ? "justify-center" : "gap-3 flex-1")}
          onClick={() => {
            if (collapsed) {
              toggleSidebar();
            } else {
              toggleSidebar();
              navigate("/dashboard");
            }
          }}
        >
          <SentrixLogo className="h-8 w-8 rounded-xl shadow-md shadow-sky-500/20 group-hover:scale-105 transition-transform" />
          {!collapsed && (
            <div className="flex flex-col min-w-0 animate-in fade-in slide-in-from-left-1">
              <span className="text-sm font-bold text-slate-900 leading-none tracking-tight truncate">SentrixDQ</span>
              <span className="text-[10px] text-sky-600 font-bold uppercase tracking-widest mt-0.5 truncate">DQ Observability</span>
            </div>
          )}
        </div>
        {!collapsed && (
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 shrink-0 rounded-full hover:bg-slate-100 text-slate-400 hover:text-slate-700"
            onClick={(e) => {
              e.stopPropagation();
              toggleSidebar();
            }}
          >
            <ChevronLeft className="h-4 w-4" />
          </Button>
        )}
      </SidebarHeader>

      <SidebarContent className="px-3 pt-4">
        {navGroups.map((group) => (
          <SidebarGroup key={group.label} className="p-0 mb-6 last:mb-0">
            {!collapsed && (
              <SidebarGroupLabel className="text-[10px] font-bold uppercase tracking-[0.18em] text-slate-400 px-3 mb-2">
                {group.label}
              </SidebarGroupLabel>
            )}
            <SidebarMenu className="space-y-1">
              {group.items.map((item) => {
                const isActive = currentPath === item.url || (item.url === "/dashboard" && currentPath === "/");
                return (
                  <SidebarMenuItem key={item.title}>
                    <SidebarMenuButton
                      asChild
                      isActive={isActive}
                      tooltip={item.title}
                      className={cn(
                        "h-10 rounded-full px-3.5 transition-all duration-200",
                        isActive
                          ? "bg-slate-900 text-white font-semibold shadow-md shadow-slate-900/10 hover:bg-slate-800 hover:text-white"
                          : "text-slate-600 hover:text-slate-900 hover:bg-slate-100/80",
                      )}
                    >
                      <NavLink to={item.url} end className="flex items-center gap-3 w-full">
                        <item.icon className="h-4 w-4 shrink-0" />
                        {!collapsed && <span className="text-[13px]">{item.title}</span>}
                      </NavLink>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                );
              })}
            </SidebarMenu>
          </SidebarGroup>
        ))}
      </SidebarContent>

      <SidebarFooter className="p-3 border-t border-slate-100/80 space-y-2">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild size="lg" className="w-full hover:bg-slate-50 rounded-2xl px-2.5" tooltip={getUserDisplayName(user)}>
              <div className="flex items-center w-full">
                <Avatar className="h-8 w-8 rounded-full border-2 border-sky-200 shadow-sm">
                  <AvatarFallback className="bg-gradient-to-br from-sky-100 to-cyan-50 text-slate-900 text-xs font-bold">
                    {getUserDisplayName(user).substring(0, 2).toUpperCase() || "US"}
                  </AvatarFallback>
                </Avatar>
                {!collapsed && (
                  <div className="flex flex-col items-start min-w-0 ml-2 flex-1">
                    <span className="text-xs font-bold text-slate-700 truncate">{getUserDisplayName(user)}</span>
                    <span className="text-[10px] text-slate-400 truncate uppercase tracking-tighter">{user?.role}</span>
                  </div>
                )}
                {!collapsed && (
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 ml-auto hover:text-red-600 hover:bg-red-50 transition-colors"
                    onClick={(e) => {
                      e.stopPropagation();
                      logout();
                    }}
                  >
                    <LogOut className="h-3.5 w-3.5" />
                  </Button>
                )}
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        {!collapsed && (
          <div className="px-2.5 pt-1 text-[10px] text-slate-400 flex items-center justify-between border-t border-slate-100/70">
            <span>Powered by</span>
            <a
              href="https://www.infoservices.com/"
              target="_blank"
              rel="noopener noreferrer"
              className="font-semibold text-sky-600 hover:text-sky-700 hover:underline transition-colors"
            >
              Info Services
            </a>
          </div>
        )}
      </SidebarFooter>
    </Sidebar>
  );
}
