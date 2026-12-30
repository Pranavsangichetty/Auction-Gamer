import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { ModeSelect } from "@/features/rooms/ModeSelect";

export const metadata: Metadata = { title: "Play an auction" };

export default function PlayPage() {
  return (
    <RequireAuth>
      <ModeSelect />
    </RequireAuth>
  );
}