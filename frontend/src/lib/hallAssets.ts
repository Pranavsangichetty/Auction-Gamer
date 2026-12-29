// Asset registry for the 3D hall. Every model is optional: when a slot has no file, or the file
// fails to load, the scene draws original procedural geometry instead. Provenance and licences
// for any file added here must be recorded in frontend/public/models/ASSETS.md.

export type AssetCategory = "characters" | "environment" | "props";

export interface AssetSlot {
  id: string;
  category: AssetCategory;
  /** Path under /models, or null while the procedural version is used. */
  url: string | null;
  /** Height in metres the model is scaled to, so any replacement keeps correct scale. */
  targetHeight: number;
}

export const HALL_ASSETS: Record<string, AssetSlot> = {
  auctioneer: { id: "auctioneer", category: "characters", url: null, targetHeight: 1.8 },
  representative: { id: "representative", category: "characters", url: null, targetHeight: 1.3 },
};

export type AssetStatus = "procedural" | "loading" | "loaded" | "fallback";

/**
 * Resolves the URL for a slot. Overrides exist so the browser test can point a slot at a missing
 * file and check the fallback; they are ignored in production builds.
 */
export function resolveAssetUrl(id: string, overrides: Record<string, string> | undefined, production: boolean): string | null {
  const slot = HALL_ASSETS[id];
  if (!slot) return null;
  const override = production ? undefined : overrides?.[id];
  const url = override ?? slot.url;
  if (!url) return null;
  // Only same-origin model paths are allowed.
  return /^\/models\/[\w/-]+\.(glb|gltf)$/.test(url) ? url : null;
}

/** Uniform scale that brings a model of the given height to the slot's target height. */
export function scaleToHeight(modelHeight: number, targetHeight: number): number {
  return modelHeight > 0 ? targetHeight / modelHeight : 1;
}
