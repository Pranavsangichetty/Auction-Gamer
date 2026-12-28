import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { FranchiseDetailView } from "@/features/catalog/FranchiseDetailView";

export const metadata: Metadata = { title: "Franchise" };

export default async function FranchisePage({ params }: { params: Promise<{ code: string }> }) {
  const { code } = await params;
  return (
    <RequireAuth>
      <FranchiseDetailView code={code} />
    </RequireAuth>
  );
}
