/**
 * INR display formatting from integer paise. Uses integer arithmetic only, so a stored
 * amount is never rounded: whole lakh amounts are exact to two crore decimals.
 */
const PAISE_PER_LAKH = 10_000_000;
const PAISE_PER_CRORE = 1_000_000_000;

function decimal(paise: number, unit: number): string {
  if (!Number.isSafeInteger(paise)) throw new RangeError("Money must be a safe integer of paise");
  const whole = Math.floor(paise / unit);
  const remainder = paise % unit;
  if (remainder === 0) return whole.toLocaleString("en-IN");
  const digits = String(unit).length - 1;
  const fraction = String(remainder).padStart(digits, "0").replace(/0+$/, "");
  return `${whole.toLocaleString("en-IN")}.${fraction}`;
}

/** 250_000_000 -> "₹25 lakh", 25_200_000_000 -> "₹25.2 crore". */
export function formatInr(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "Not published";
  if (paise >= PAISE_PER_CRORE) return `₹${decimal(paise, PAISE_PER_CRORE)} crore`;
  if (paise >= PAISE_PER_LAKH) return `₹${decimal(paise, PAISE_PER_LAKH)} lakh`;
  return `₹${decimal(paise, 100)}`;
}

/** Compact form for dense tables: "₹25.2 Cr" or "₹30 L". */
export function formatInrShort(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return "—";
  if (paise >= PAISE_PER_CRORE) return `₹${decimal(paise, PAISE_PER_CRORE)} Cr`;
  if (paise >= PAISE_PER_LAKH) return `₹${decimal(paise, PAISE_PER_LAKH)} L`;
  return `₹${decimal(paise, 100)}`;
}

export const ROLE_LABEL: Record<string, string> = {
  BATTER: "Batter",
  BOWLER: "Bowler",
  ALL_ROUNDER: "All-rounder",
  WICKETKEEPER: "Wicketkeeper",
};

export const ACQUISITION_LABEL: Record<string, string> = {
  RETAINED: "Retained",
  TRADE: "Traded in",
  AUCTION: "Auction buy",
  REPLACEMENT: "Replacement",
};

export function capitalise(text: string): string {
  return text.charAt(0) + text.slice(1).toLowerCase();
}
