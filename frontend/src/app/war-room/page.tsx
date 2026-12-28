import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { WarRoom } from "@/features/auth/WarRoom";

export const metadata: Metadata = { title: "War room" };

export default function WarRoomPage() {
  return (
    <RequireAuth>
      <WarRoom />
    </RequireAuth>
  );
}
