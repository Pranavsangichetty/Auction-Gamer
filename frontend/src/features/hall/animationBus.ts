// A tiny timeline store for one-off 3D animations. It lives outside React state and outside
// auction state: cues are written once and read every frame by the characters, then expire.

import type { Cue } from "@/lib/hallCues";

export const CUE_MS: Record<Cue["type"], number> = { bid: 1600, sold: 3600, unsold: 2600, present: 1200 };

export interface Playing {
  cue: Cue;
  start: number;
}

export class AnimationBus {
  private playing: Playing[] = [];

  push(cue: Cue, now = performance.now()) {
    this.playing = [...this.playing.filter((p) => now - p.start < CUE_MS[p.cue.type]), { cue, start: now }];
  }

  /** The newest live cue matching the filter, with its progress from 0 to 1. */
  latest(now: number, match: (c: Cue) => boolean): { cue: Cue; t: number; elapsed: number } | null {
    for (let i = this.playing.length - 1; i >= 0; i--) {
      const p = this.playing[i];
      const elapsed = now - p.start;
      if (elapsed < CUE_MS[p.cue.type] && match(p.cue)) return { cue: p.cue, t: elapsed / CUE_MS[p.cue.type], elapsed };
    }
    return null;
  }

  active(now: number) {
    return this.playing.some((p) => now - p.start < CUE_MS[p.cue.type]);
  }

  clear() {
    this.playing = [];
  }
}

/** Smooth 0 to 1 to 0 envelope: rises over `inn`, holds, falls over the final `out` (fractions of t). */
export function envelope(t: number, inn = 0.2, out = 0.25) {
  if (t <= 0 || t >= 1) return 0;
  const ease = (x: number) => x * x * (3 - 2 * x);
  if (t < inn) return ease(t / inn);
  if (t > 1 - out) return ease((1 - t) / out);
  return 1;
}
