import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/data";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { RoomJoin } from "@/features/rooms/RoomJoin";

export const metadata: Metadata = { title: "Join a room" };

export default function JoinRoomPage() {
  return (
    <RequireAuth>
      <Suspense fallback={<Loading label="Loading" />}>
        <RoomJoin />
      </Suspense>
    </RequireAuth>
  );
}