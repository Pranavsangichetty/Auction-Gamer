"use client";

// Host action helpers shared by the Solo room and the Hybrid and Multiplayer lobby.

import { useState } from "react";
import type { ReactNode } from "react";

import { Badge } from "@/components/data";
import type { Snapshot } from "@/lib/api/auction-types";
import { ApiError, apiFetch } from "@/lib/api/client";

/** Host-only actions sit in a visibly separate panel. */
export function HostPanel({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-3xl border border-dashed border-gold-400/50 bg-gold-400/5 p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-display text-2xl uppercase tracking-wider">{title}</h2>
        <Badge tone="gold">Host only</Badge>
      </div>
      {children}
    </section>
  );
}

export const CANCEL_CONFIRM =
  "Cancel the whole auction? Players already sold stay sold and their results are kept, but no further players can be auctioned. This cannot be undone.";

export function useAction(adopt: (s: Snapshot) => void) {
  const [pending, setPending] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const run = async (key: string, path: string, confirmText?: string) => {
    if (pending) return; // one action at a time, even during slow networks
    if (confirmText && !window.confirm(confirmText)) return;
    setPending(key);
    setError(null);
    try {
      adopt(await apiFetch<Snapshot>(path, { method: "POST" }));
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(0, "UNKNOWN", "Something went wrong"));
    } finally {
      setPending(null);
    }
  };
  return { pending, error, run };
}
