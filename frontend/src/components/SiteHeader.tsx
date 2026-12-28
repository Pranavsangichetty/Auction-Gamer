"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";

import { Button } from "@/components/ui";
import { useAuth } from "@/features/auth/AuthProvider";

export function SiteHeader() {
  const { status, user, logout } = useAuth();
  const router = useRouter();

  return (
    <header className="relative z-10 border-b border-white/10 bg-arena-950/60 backdrop-blur">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-4 sm:px-6">
        <Link href="/" className="group flex items-center gap-3" aria-label="Auction Gamer home">
          <span className="grid size-10 place-items-center rounded-xl bg-gradient-to-b from-gold-400 to-gold-600 font-display text-xl text-arena-950 shadow-lg">
            AG
          </span>
          <span className="font-display text-2xl uppercase tracking-widest">
            Auction <span className="gold-text">Gamer</span>
          </span>
        </Link>

        <nav className="flex items-center gap-2 sm:gap-3">
          {status === "authenticated" && user ? (
            <>
              <Link href="/war-room" className="hidden text-sm text-white/70 hover:text-white sm:inline">
                {user.display_name}
              </Link>
              <Button
                variant="ghost"
                className="px-4 py-2 text-base"
                onClick={async () => {
                  await logout();
                  router.replace("/login");
                }}
              >
                Sign out
              </Button>
            </>
          ) : status === "anonymous" ? (
            <>
              <Link href="/login" className="px-3 py-2 text-sm font-semibold uppercase tracking-widest text-white/80 hover:text-white">
                Sign in
              </Link>
              <Link
                href="/register"
                className="rounded-xl bg-gradient-to-b from-gold-400 to-gold-600 px-4 py-2 font-display text-base uppercase tracking-wider text-arena-950"
              >
                Join
              </Link>
            </>
          ) : null}
        </nav>
      </div>
    </header>
  );
}
