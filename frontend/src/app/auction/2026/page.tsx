import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { AuctionOverviewView } from "@/features/catalog/AuctionOverviewView";

export const metadata: Metadata = { title: "IPL 2026 auction" };

export default function Auction2026Page() {
  return (
    <RequireAuth>
      <AuctionOverviewView />
    </RequireAuth>
  );
}
