import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { AuctionOverviewView } from "@/features/catalog/AuctionOverviewView";

export async function generateMetadata({ params }: { params: Promise<{ year: string }> }): Promise<Metadata> {
  const { year } = await params;
  return { title: `IPL ${year} auction` };
}

export default async function AuctionYearPage({ params }: { params: Promise<{ year: string }> }) {
  const { year } = await params;
  // Only a four-digit season reaches the API; the API returns 404 for seasons without data.
  if (!/^\d{4}$/.test(year)) notFound();
  return (
    <RequireAuth>
      <AuctionOverviewView year={Number(year)} />
    </RequireAuth>
  );
}
