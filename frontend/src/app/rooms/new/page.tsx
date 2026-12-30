import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { SoloLobby } from "@/features/solo/SoloLobby";

export const metadata: Metadata = { title: "Create a room" };

export default async function NewRoomPage({ searchParams }: { searchParams: Promise<{ mode?: string }> }) {
  const { mode } = await searchParams;
  return (
    <RequireAuth>
      <SoloLobby mode={mode === "MULTIPLAYER" ? "MULTIPLAYER" : "HYBRID"} />
    </RequireAuth>
  );
}