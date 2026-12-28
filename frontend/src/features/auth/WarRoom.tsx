"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { Alert, Button, Panel, Spinner } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError, authApi } from "@/lib/api/client";
import type { SessionInfo } from "@/lib/api/types";

function describeDevice(ua: string | null): string {
  if (!ua) return "Unknown device";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "Browser";
  const os = /Windows/.test(ua) ? "Windows" : /Mac OS/.test(ua) ? "macOS" : /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iOS" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

/** Owner landing area: profile and session management. The auction floor arrives in later phases. */
export function WarRoom() {
  const { user, logoutEverywhere } = useAuth();
  const router = useRouter();
  const [sessions, setSessions] = useState<SessionInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setSessions(await authApi.sessions());
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load sessions");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function revoke(id: string) {
    setBusyId(id);
    try {
      await authApi.revokeSession(id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not end that session");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-8">
      <header>
        <p className="text-xs font-semibold uppercase tracking-[0.3em] text-gold-300">Owner war room</p>
        <h1 className="mt-2 font-display text-5xl uppercase tracking-tight sm:text-6xl">
          Welcome, <span className="gold-text">{user?.display_name}</span>
        </h1>
        <p className="mt-3 max-w-2xl text-white/65">
          Your seat is secured. Study the{" "}
          <Link href="/franchises" className="text-gold-300 underline underline-offset-2">franchises</Link>, the{" "}
          <Link href="/players" className="text-gold-300 underline underline-offset-2">player pool</Link> and the{" "}
          <Link href="/auction/2026" className="text-gold-300 underline underline-offset-2">2026 auction record</Link>.
          Rooms and the live auction floor open in upcoming releases.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">
        <Panel>
          <h2 className="font-display text-2xl uppercase tracking-wider">Owner profile</h2>
          <dl className="mt-5 space-y-4 text-sm">
            <div>
              <dt className="text-xs uppercase tracking-[0.2em] text-white/45">Email</dt>
              <dd className="mt-1 break-all text-white">{user?.email}</dd>
            </div>
            <div>
              <dt className="text-xs uppercase tracking-[0.2em] text-white/45">Member since</dt>
              <dd className="mt-1 text-white">{user ? dateFmt.format(new Date(user.created_at)) : null}</dd>
            </div>
          </dl>
        </Panel>

        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="font-display text-2xl uppercase tracking-wider">Active sessions</h2>
            <Button
              variant="danger"
              className="px-4 py-2 text-sm"
              onClick={async () => {
                await logoutEverywhere();
                router.replace("/login");
              }}
            >
              Sign out everywhere
            </Button>
          </div>
          <div className="mt-5">
            {error && <Alert>{error}</Alert>}
            {!sessions && !error && (
              <p role="status" className="flex items-center gap-2 text-white/60">
                <Spinner /> Loading sessions
              </p>
            )}
            {sessions && (
              <ul className="divide-y divide-white/10">
                {sessions.map((s) => (
                  <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                    <div>
                      <p className="font-medium text-white">
                        {describeDevice(s.user_agent)}
                        {s.is_current && (
                          <span className="ml-2 rounded-full bg-pitch-400/15 px-2 py-0.5 text-xs font-semibold uppercase tracking-wider text-pitch-400">
                            This device
                          </span>
                        )}
                      </p>
                      <p className="text-xs text-white/50">
                        Signed in {dateFmt.format(new Date(s.created_at))}
                        {s.ip_address ? ` from ${s.ip_address}` : ""}
                      </p>
                    </div>
                    {!s.is_current && (
                      <Button
                        variant="ghost"
                        className="px-3 py-1.5 text-sm"
                        pending={busyId === s.id}
                        onClick={() => revoke(s.id)}
                      >
                        End session
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Panel>
      </div>
    </div>
  );
}
