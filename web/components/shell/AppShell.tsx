"use client";

import type { ReactNode } from "react";
import { DataProvider, useData } from "@/lib/store";
import { Sidebar } from "@/components/shell/Sidebar";
import { Topbar } from "@/components/shell/Topbar";
import { TourProvider } from "@/components/tour/TourProvider";
import { GuideBar } from "@/components/tour/GuideBar";
import { CoachMark } from "@/components/tour/CoachMark";
import { StartHere } from "@/components/tour/StartHere";
import { DemoBar } from "@/components/tour/DemoBar";
import { Callout } from "@/components/ui";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <DataProvider>
      <TourProvider>
        <div className="flex min-h-screen">
          <Sidebar />
          <div className="flex min-w-0 flex-1 flex-col">
            <Topbar />
            <GuideBar />
            <ApiError />
            <main className="flex-1">{children}</main>
            <DemoBar />
          </div>
        </div>
        <CoachMark />
        <StartHere />
      </TourProvider>
    </DataProvider>
  );
}

function ApiError() {
  const { error } = useData();
  if (!error) return null;
  return (
    <div className="px-6 pt-4">
      <Callout tone="red" title="Can't reach the GroupPilot API">
        {error}. Start it with <code>make api</code> (and the mock with <code>make mock</code>), then refresh.
      </Callout>
    </div>
  );
}
