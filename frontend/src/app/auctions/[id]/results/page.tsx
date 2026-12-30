import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { ResultsDashboard } from "@/features/results/ResultsDashboard";

export const metadata: Metadata = { title: "Auction results" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Final results of a completed Solo, Hybrid or Multiplayer auction. */
export default async function AuctionResultsPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Only a well-formed id reaches the API; the API returns 404 to anyone who is not a member.
  if (!UUID.test(id)) notFound();
  return (
    <RequireAuth>
      <ResultsDashboard auctionId={id} />
    </RequireAuth>
  );
}
