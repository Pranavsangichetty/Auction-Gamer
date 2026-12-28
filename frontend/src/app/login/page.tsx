import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { FullScreenLoader, Panel } from "@/components/ui";
import { LoginForm } from "@/features/auth/LoginForm";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <div className="mx-auto max-w-md">
      <Panel>
        <h1 className="font-display text-4xl uppercase tracking-wide">
          Return to the <span className="gold-text">table</span>
        </h1>
        <p className="mb-8 mt-2 text-white/60">Sign in to take your franchise seat.</p>
        <Suspense fallback={<FullScreenLoader label="Loading" />}>
          <LoginForm />
        </Suspense>
        <p className="mt-6 text-center text-sm text-white/60">
          New owner?{" "}
          <Link href="/register" className="font-semibold text-gold-300 hover:text-gold-400">
            Create an account
          </Link>
        </p>
      </Panel>
    </div>
  );
}
