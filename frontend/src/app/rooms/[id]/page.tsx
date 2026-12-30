import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { SoloRoom } from "@/features/solo/SoloRoom";

export const metadata: Metadata = { title: "Auction room" };

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Hybrid and Multiplayer rooms use the same live room as Solo; it shows the lobby until start. */
export default async function RoomPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Only a well-formed id reaches the API; the API returns 404 to anyone who is not a member.
  if (!UUID.test(id)) notFound();
  return (
    <RequireAuth>
      <SoloRoom auctionId={id} />
    </RequireAuth>
  );
}