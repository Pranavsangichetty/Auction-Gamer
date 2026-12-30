import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { TournamentView } from "@/features/tournaments/TournamentView";

export const metadata: Metadata = { title: "Tournament" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A tournament built from a completed auction. */
export default async function TournamentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Only a well-formed id reaches the API; the API returns 404 to anyone who is not a member.
  if (!UUID.test(id)) notFound();
  return (
    <RequireAuth>
      <TournamentView tournamentId={id} />
    </RequireAuth>
  );
}
