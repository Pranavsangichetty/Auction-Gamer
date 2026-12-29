import { clsx } from "@/components/ui/clsx";

// Display colours for franchise identity only; no official logo assets are used.
const COLOURS: Record<string, string> = {
  CSK: "from-yellow-300 to-yellow-500 text-blue-950",
  DC: "from-blue-500 to-red-500 text-white",
  GT: "from-slate-700 to-sky-900 text-amber-200",
  KKR: "from-purple-700 to-purple-900 text-amber-300",
  LSG: "from-sky-400 to-blue-700 text-white",
  MI: "from-blue-500 to-blue-800 text-amber-200",
  PBKS: "from-red-500 to-red-700 text-white",
  RCB: "from-red-600 to-zinc-900 text-amber-200",
  RR: "from-pink-500 to-blue-800 text-white",
  SRH: "from-orange-500 to-orange-700 text-black",
};

export function FranchiseBadge({ code, size = "md" }: { code: string | null; size?: "sm" | "md" | "lg" }) {
  if (!code) return <span className="text-white/40">None</span>;
  return (
    <span
      className={clsx(
        "inline-grid place-items-center rounded-xl bg-gradient-to-br font-display tracking-wider shadow",
        COLOURS[code] ?? "from-white/20 to-white/5 text-white",
        size === "sm" && "h-7 min-w-11 px-1.5 text-sm",
        size === "md" && "h-10 min-w-14 px-2 text-lg",
        size === "lg" && "h-16 min-w-24 px-3 text-3xl",
      )}
    >
      {code}
    </span>
  );
}

export const PERSONALITY_LABEL: Record<string, string> = {
  STRATEGIC_BUYER: "Strategic Buyer",
  AGGRESSIVE_BIDDER: "Aggressive Bidder",
  BOWLING_SPECIALIST: "Bowling Specialist",
  YOUNG_TALENT_HUNTER: "Young Talent Hunter",
  BALANCED_FRANCHISE: "Balanced Franchise",
  DATA_DRIVEN_BIDDER: "Data-Driven Bidder",
};
