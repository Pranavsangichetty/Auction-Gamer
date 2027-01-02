import type { Metadata } from "next";

import { AnalyticsDashboard } from "@/features/analytics/AnalyticsDashboard";
import { RequireAuth } from "@/features/auth/RequireAuth";

export const metadata: Metadata = { title: "Analytics" };

/** CFAI analytics over finished auctions the signed-in user hosted or played in. */
export default function AnalyticsPage() {
  return (
    <RequireAuth>
      <AnalyticsDashboard />
    </RequireAuth>
  );
}
