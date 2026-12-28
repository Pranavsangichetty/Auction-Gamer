import type { Metadata } from "next";
import { Suspense } from "react";

import { Loading } from "@/components/data";
import { RequireAuth } from "@/features/auth/RequireAuth";
import { PlayerDirectory } from "@/features/catalog/PlayerDirectory";

export const metadata: Metadata = { title: "Players" };

export default function PlayersPage() {
  return (
    <RequireAuth>
      <Suspense fallback={<Loading label="Loading players" />}>
        <PlayerDirectory />
      </Suspense>
    </RequireAuth>
  );
}
