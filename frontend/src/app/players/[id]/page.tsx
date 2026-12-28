import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { PlayerProfile } from "@/features/catalog/PlayerProfile";

export const metadata: Metadata = { title: "Player" };

export default async function PlayerPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <RequireAuth>
      <PlayerProfile id={id} />
    </RequireAuth>
  );
}
