"use client";

import { clsx } from "./clsx";
import { useId } from "react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={clsx(
        "inline-block size-4 animate-spin rounded-full border-2 border-current border-r-transparent",
        className,
      )}
    />
  );
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  pending?: boolean;
  variant?: "gold" | "ghost" | "danger";
};

export function Button({ pending, variant = "gold", className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || pending}
      aria-busy={pending || undefined}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-xl px-5 py-3 font-display text-lg uppercase tracking-wider transition",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-gold-400 disabled:cursor-not-allowed disabled:opacity-60",
        variant === "gold" &&
          "bg-gradient-to-b from-gold-400 to-gold-600 text-arena-950 shadow-[0_8px_30px_-8px_rgb(248_205_92/0.6)] hover:from-gold-300 hover:to-gold-500",
        variant === "ghost" && "border border-white/15 bg-white/5 text-white hover:bg-white/10",
        variant === "danger" && "border border-ember-500/50 bg-ember-500/10 text-ember-500 hover:bg-ember-500/20",
        className,
      )}
    >
      {pending && <Spinner />}
      {children}
    </button>
  );
}

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string; error?: string };

export function TextField({ label, hint, error, className, ...rest }: FieldProps) {
  const id = useId();
  const describedBy = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className={className}>
      <label htmlFor={id} className="mb-1.5 block text-xs font-semibold uppercase tracking-[0.2em] text-white/60">
        {label}
      </label>
      <input
        id={id}
        {...rest}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={clsx(
          "w-full rounded-xl border bg-arena-950/70 px-4 py-3 text-base text-white placeholder:text-white/30",
          "outline-none transition focus:border-gold-400 focus:ring-2 focus:ring-gold-400/30",
          error ? "border-ember-500/70" : "border-white/10",
        )}
      />
      {error ? (
        <p id={`${id}-error`} className="mt-1.5 text-sm text-ember-500">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-white/45">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function Alert({ children, tone = "error" }: { children: ReactNode; tone?: "error" | "info" }) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={clsx(
        "rounded-xl border px-4 py-3 text-sm",
        tone === "error" ? "border-ember-500/40 bg-ember-500/10 text-orange-200" : "border-gold-400/30 bg-gold-400/10 text-gold-300",
      )}
    >
      {children}
    </div>
  );
}

export function FullScreenLoader({ label }: { label: string }) {
  return (
    <div role="status" className="flex min-h-[60vh] flex-col items-center justify-center gap-4 text-white/70">
      <Spinner className="size-8 text-gold-400" />
      <p className="font-display text-xl uppercase tracking-widest">{label}</p>
    </div>
  );
}

export function Panel({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <section
      className={clsx(
        "relative overflow-hidden rounded-3xl border border-white/10 bg-arena-900/70 p-6 shadow-2xl backdrop-blur-md sm:p-8",
        className,
      )}
    >
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-gold-400/70 to-transparent" />
      {children}
    </section>
  );
}
