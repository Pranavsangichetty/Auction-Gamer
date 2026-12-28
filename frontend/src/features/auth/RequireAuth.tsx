"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import type { ReactNode } from "react";

import { FullScreenLoader } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";

/**
 * Client-side route guard for UX only. The API enforces authorization on every request,
 * so bypassing this component never exposes protected data.
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (status === "anonymous") router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [status, router, pathname]);

  if (status !== "authenticated") return <FullScreenLoader label="Checking your credentials" />;
  return <>{children}</>;
}
