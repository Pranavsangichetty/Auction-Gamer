/** Only allow same-site relative redirects after sign-in (prevents open redirects). */
export function safeNextPath(raw: string | null, fallback = "/war-room"): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return fallback;
  return raw;
}
