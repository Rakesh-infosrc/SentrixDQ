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
import { BarChart3, Bell, Database, Link2, ChevronLeft, LogOut, Sparkles } from "lucide-react";
import { useLocation, useNavigate } from "react-router-dom";
import { cn } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";

type NavItem = {
  title: string;
  url: string;
  icon: typeof BarChart3;
};

const menuGroups: { label: string; items: NavItem[] }[] = [
  {
    label: "Platform",
    items: [
      { title: "Dashboard", url: "/dashboard", icon: BarChart3 },
      { title: "Asset Catalog", url: "/tables", icon: Database },
      { title: "Alerts & Gates", url: "/alerts", icon: Bell },
      { title: "Integrations", url: "/integrations", icon: Link2 },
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
  const { user, logout, isWorkspaceNative } = useAuth();
  const navGroups = menuGroups.map((group) => ({
    ...group,
    items: group.items.filter((item) => !(isWorkspaceNative && item.url === "/integrations")),
  }));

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
          <div className="h-8 w-8 rounded-full bg-gradient-to-br from-sky-400 via-cyan-500 to-slate-900 flex items-center justify-center shrink-0 shadow-md shadow-sky-500/20 group-hover:scale-105 transition-transform">
            <Sparkles className="h-4 w-4 text-white" />
          </div>
          {!collapsed && (
            <div className="flex flex-col min-w-0 animate-in fade-in slide-in-from-left-1">
              <span className="text-sm font-bold text-slate-900 leading-none tracking-tight truncate">Data Sentinel</span>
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
                        <item.icon className={cn("h-4 w-4 shrink-0", isActive ? "text-sky-300" : "text-slate-400")} />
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

      <SidebarFooter className="p-3 border-t border-slate-100/80">
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild size="lg" className="w-full hover:bg-slate-50 rounded-2xl px-2.5" tooltip={user?.username}>
              <div className="flex items-center w-full">
                <Avatar className="h-8 w-8 rounded-full border-2 border-sky-200 shadow-sm">
                  <AvatarFallback className="bg-gradient-to-br from-sky-100 to-cyan-50 text-slate-900 text-xs font-bold">
                    {user?.username?.substring(0, 2).toUpperCase() || "US"}
                  </AvatarFallback>
                </Avatar>
                {!collapsed && (
                  <div className="flex flex-col items-start min-w-0 ml-2 flex-1">
                    <span className="text-xs font-bold text-slate-700 truncate">{user?.username}</span>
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
      </SidebarFooter>
    </Sidebar>
  );
}
