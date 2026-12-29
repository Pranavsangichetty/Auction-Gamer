import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { SeasonRegistry } from "@/features/catalog/SeasonRegistry";

export const metadata: Metadata = { title: "Seasons" };

export default function SeasonsPage() {
  return (
    <RequireAuth>
      <SeasonRegistry />
    </RequireAuth>
  );
}
