"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { Button } from "@/components/ui";
import { clsx } from "@/components/ui/clsx";
import { useAuth } from "@/features/auth/AuthProvider";

const NAV = [
  { href: "/play", label: "Play" },
  { href: "/solo", label: "Solo auction" },
  { href: "/seasons", label: "Seasons" },
  { href: "/franchises", label: "Franchises" },
  { href: "/players", label: "Players" },
  { href: "/auction/2026", label: "Auction 2026" },
  { href: "/analytics", label: "Analytics" },
];

export function SiteHeader() {
  const { status, user, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  return (
    <header className="relative z-10 border-b border-white/10 bg-arena-950/60 backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
        <Link href="/" className="group flex items-center gap-3" aria-label="Auction Gamer home">
          <span className="grid size-10 place-items-center rounded-xl bg-gradient-to-b from-gold-400 to-gold-600 font-display text-xl text-arena-950 shadow-lg">
            AG
          </span>
          <span className="font-display text-2xl uppercase tracking-widest">
            Auction <span className="gold-text">Gamer</span>
          </span>
        </Link>

        {status === "authenticated" && (
          <nav aria-label="Main" className="order-3 flex w-full gap-1 overflow-x-auto md:order-none md:w-auto">
            {NAV.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={clsx(
                    "whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold uppercase tracking-widest transition",
                    active ? "bg-gold-400/15 text-gold-300" : "text-white/65 hover:text-white",
                  )}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
        )}

        <nav aria-label="Account" className="flex items-center gap-2 sm:gap-3">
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
