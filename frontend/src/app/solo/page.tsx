import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { SoloLobby } from "@/features/solo/SoloLobby";

export const metadata: Metadata = { title: "Solo auction" };

export default function SoloPage() {
  return (
    <RequireAuth>
      <SoloLobby />
    </RequireAuth>
  );
}
