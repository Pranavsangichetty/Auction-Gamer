import type { Metadata, Viewport } from "next";
import { Barlow_Condensed, Inter } from "next/font/google";

import { SiteHeader } from "@/components/SiteHeader";
import { AuthProvider } from "@/features/auth/AuthProvider";

import "./globals.css";

const display = Barlow_Condensed({
  subsets: ["latin"],
  weight: ["600", "700", "800"],
  variable: "--font-display-face",
});
const body = Inter({ subsets: ["latin"], variable: "--font-body-face" });

export const metadata: Metadata = {
  title: { default: "Auction Gamer", template: "%s | Auction Gamer" },
  description: "Build your franchise in a live IPL-style auction against rival owners and AI.",
};

export const viewport: Viewport = { themeColor: "#04060f" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${display.variable} ${body.variable}`}>
      <body className="arena-backdrop min-h-dvh antialiased">
        <div aria-hidden className="floor-grid pointer-events-none fixed inset-0" />
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-gold-400 focus:px-4 focus:py-2 focus:text-arena-950"
        >
          Skip to content
        </a>
        <AuthProvider>
          <SiteHeader />
          <main id="main" className="relative z-0 mx-auto w-full max-w-6xl px-4 py-10 sm:px-6 sm:py-16">
            {children}
          </main>
        </AuthProvider>
      </body>
    </html>
  );
}
