import * as React from "react";
import { Outlet, useLocation } from "react-router-dom";
import { AppHeader } from "@/components/app/AppHeader";
import { LakebaseSandboxBanner } from "@/components/app/LakebaseBranchControl";
import { SidebarProvider, SidebarInset } from "@/components/ui/sidebar";
import { AppSidebar } from "@/components/app/AppSidebar";
import { purgeOrphanedUiLayersDeferred } from "@/lib/purge-ui-layers";

export default function AppLayout() {
  const location = useLocation();
  const outletKey = location.pathname;

  React.useEffect(() => {
    return purgeOrphanedUiLayersDeferred(400);
  }, [outletKey]);

  return (
    <SidebarProvider defaultOpen={true}>
      <div className="flex h-svh w-full bg-[#EFF3F7]">
        <AppSidebar />

        <SidebarInset className="flex flex-col min-w-0 flex-1 overflow-hidden bg-[#EFF3F7]">
          <AppHeader />
          <LakebaseSandboxBanner />

          <div className="flex-1 min-h-0 overflow-y-auto px-3 py-3 md:px-6 lg:px-8 bg-[#EFF3F7] relative">
            <div className="max-w-[1600px] mx-auto h-full min-h-0">
              <div key={outletKey} className="h-full min-h-0">
                <Outlet />
              </div>
            </div>
          </div>
        </SidebarInset>
      </div>
    </SidebarProvider>
  );
}
