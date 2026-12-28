import type { Metadata } from "next";
import Link from "next/link";

import { Panel } from "@/components/ui";
import { RegisterForm } from "@/features/auth/RegisterForm";

export const metadata: Metadata = { title: "Create account" };

export default function RegisterPage() {
  return (
    <div className="mx-auto max-w-md">
      <Panel>
        <h1 className="font-display text-4xl uppercase tracking-wide">
          Become a <span className="gold-text">franchise owner</span>
        </h1>
        <p className="mb-8 mt-2 text-white/60">Create your account to join the auction.</p>
        <RegisterForm />
        <p className="mt-6 text-center text-sm text-white/60">
          Already an owner?{" "}
          <Link href="/login" className="font-semibold text-gold-300 hover:text-gold-400">
            Sign in
          </Link>
        </p>
      </Panel>
    </div>
  );
}
