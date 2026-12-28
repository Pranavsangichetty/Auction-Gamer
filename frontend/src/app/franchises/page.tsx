import type { Metadata } from "next";

import { RequireAuth } from "@/features/auth/RequireAuth";
import { FranchiseDirectory } from "@/features/catalog/FranchiseDirectory";

export const metadata: Metadata = { title: "Franchises" };

export default function FranchisesPage() {
  return (
    <RequireAuth>
      <FranchiseDirectory />
    </RequireAuth>
  );
}
