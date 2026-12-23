// Game 1.4.0 side content — the stages that are NOT a campaign / Plaguelands step: the two dungeons
// (Gold Smelter, Resource Sanctuary), the two rifts (Shining, Radiant) and the guild Soulstone Altar.
//
// Their game `act-stageNo` is meaningless and COLLIDES with real stages (the Tier-I altar demon is
// act 1 / stage 10 on Hell — the Act-1 boss's code; the Tier-III demon is act 23 / stage 5 — "P-5" of
// the Plaguelands; the three tiers of a dungeon all share "3-13"). So a side-content stage gets its own
// stable, non-localized CODE in the run record (unique per stage, never parsed as a campaign code) and a
// localized LABEL at render. Both derive from the stage key alone, so old records (stored before this,
// with the colliding code) still render the right label.
import stagesData from "./data/stages.json";
import type { DictKey } from "./i18n/en-us.js";

export type SideContentKind = "goldDungeon" | "materialDungeon" | "rift" | "radiantRift" | "guildAltar";

/** stages.json `type` → kind. Shared with the planner, which keeps these stages out of its farm model. */
export const SIDE_CONTENT_KIND_BY_TYPE: Readonly<Record<string, SideContentKind>> = {
  GOLDDUNGEON: "goldDungeon",
  MATERIALDUNGEON: "materialDungeon",
  CRACK: "rift",
  DEEPCRACK: "radiantRift",
  GUILDBOSS: "guildAltar",
};

/** Code prefix per kind (record `stage` field): "GS-3" = Gold Smelter tier 3, "SR-80" = Shining Rift Lv80. */
const CODE_PREFIX: Readonly<Record<SideContentKind, string>> = {
  goldDungeon: "GS",
  materialDungeon: "RS",
  rift: "SR",
  radiantRift: "RR",
  guildAltar: "SA",
};

/** Localized label template per kind (`{n}` = the tier or rift level). */
const LABEL_KEY: Readonly<Record<SideContentKind, DictKey>> = {
  goldDungeon: "stage.goldDungeon",
  materialDungeon: "stage.materialDungeon",
  rift: "stage.rift",
  radiantRift: "stage.radiantRift",
  guildAltar: "stage.guildAltar",
};

export interface SideContent {
  kind: SideContentKind;
  /** Dungeon / altar tier (1–3), or the rift's level (40, 50, 65, 80, 90). */
  n: number;
}

/** The number a stage key carries: the last digit for dungeons and the altar (401143 → tier 3,
 *  501002 → tier 2), the last two for rifts (301165 → Lv65). The 1.4.0 key scheme, pinned by tests. */
function numberOf(kind: SideContentKind, key: number): number {
  return kind === "rift" || kind === "radiantRift" ? key % 100 : key % 10;
}

const byKey = new Map<number, SideContent>();
for (const s of stagesData as Array<{ key: number; type?: string }>) {
  const kind = s.type ? SIDE_CONTENT_KIND_BY_TYPE[s.type] : undefined;
  if (kind) byKey.set(s.key, { kind, n: numberOf(kind, s.key) });
}

/** The side-content identity of a stage key, or null for a campaign / Plaguelands / unknown stage. */
export function sideContentOf(stageKey: number | null | undefined): SideContent | null {
  return stageKey == null ? null : (byKey.get(stageKey) ?? null);
}

/** A side-content run is exempt from the 15s count floor (like x-10): it is short by design. */
export function isFloorExempt(stageKey: number | null | undefined): boolean {
  return sideContentOf(stageKey) !== null;
}

/** Stable record code ("GS-3", "RS-1", "SR-80", "RR-40", "SA-2"). */
export function sideContentCode(sc: SideContent): string {
  return `${CODE_PREFIX[sc.kind]}-${sc.n}`;
}

/** Localized label ("Gold Smelter T3", "闪耀裂隙 Lv80") via a translate fn bound to the UI locale. */
export function sideContentLabel(
  sc: SideContent,
  t: (key: DictKey, vars?: Record<string, string | number>) => string,
): string {
  return t(LABEL_KEY[sc.kind], { n: sc.n });
}

/** What every surface shows for a stage: the localized side-content label when the key is side
 *  content, else the stored compact code ("3-9", "P-20", "?"). */
export function stageTitle(
  code: string,
  stageKey: number | null | undefined,
  t: (key: DictKey, vars?: Record<string, string | number>) => string,
): string {
  const sc = sideContentOf(stageKey);
  return sc ? sideContentLabel(sc, t) : code;
}
