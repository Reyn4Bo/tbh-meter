import { describe, expect, it } from "vitest";
import stagesData from "../data/stages.json";
import { tFor } from "../i18n/index.js";
import {
  SIDE_CONTENT_KIND_BY_TYPE,
  sideContentCode,
  sideContentLabel,
  sideContentOf,
  stageTitle,
} from "../side-content.js";
import { parseStageCode } from "../stage-code.js";

const stages = stagesData as Array<{ key: number; type?: string; act: number; stageNo: number }>;
const side = stages.filter((s) => s.type && s.type in SIDE_CONTENT_KIND_BY_TYPE);
const en = (k: Parameters<typeof tFor>[1], v?: Record<string, string | number>) => tFor("en-us", k, v);
const zh = (k: Parameters<typeof tFor>[1], v?: Record<string, string | number>) => tFor("zh-hans", k, v);

describe("sideContentOf", () => {
  it("reads the kind and the tier / rift level off the 1.4.0 stage keys", () => {
    expect(sideContentOf(402143)).toEqual({ kind: "goldDungeon", n: 3 });
    expect(sideContentOf(401111)).toEqual({ kind: "materialDungeon", n: 1 });
    expect(sideContentOf(301165)).toEqual({ kind: "rift", n: 65 });
    expect(sideContentOf(302190)).toEqual({ kind: "radiantRift", n: 90 });
    expect(sideContentOf(501002)).toEqual({ kind: "guildAltar", n: 2 });
  });

  it("is null for a campaign / Plaguelands / unknown / missing key", () => {
    expect(sideContentOf(4309)).toBeNull();
    expect(sideContentOf(201420)).toBeNull();
    expect(sideContentOf(999999)).toBeNull();
    expect(sideContentOf(null)).toBeNull();
    expect(sideContentOf(undefined)).toBeNull();
  });

  it("covers every side-content stage of the bundled data, with plausible numbers (key-scheme tripwire)", () => {
    expect(side.length).toBeGreaterThan(0);
    for (const s of side) {
      const sc = sideContentOf(s.key);
      expect(sc, `stage ${s.key}`).not.toBeNull();
      if (sc!.kind === "rift" || sc!.kind === "radiantRift") expect([40, 50, 65, 80, 90]).toContain(sc!.n);
      else expect(sc!.n, `stage ${s.key}`).toBeGreaterThanOrEqual(1);
      if (sc!.kind !== "rift" && sc!.kind !== "radiantRift") expect(sc!.n).toBeLessThanOrEqual(3);
    }
  });
});

describe("sideContentCode", () => {
  it("is unique per (stage, difficulty) and never parses as a campaign code", () => {
    // Uniqueness within a difficulty is what the runs filter needs (mode is its own facet).
    const seen = new Map<string, number>();
    for (const s of side) {
      const code = sideContentCode(sideContentOf(s.key)!);
      expect(parseStageCode(code), code).toBeNull();
      const id = `${code}|${(s as { difficulty?: string }).difficulty}`;
      expect(seen.has(id), `${id} used by ${seen.get(id)} and ${s.key}`).toBe(false);
      seen.set(id, s.key);
    }
  });
});

describe("labels", () => {
  it("renders the localized name with the tier / level", () => {
    expect(sideContentLabel(sideContentOf(402143)!, en)).toBe("Gold Smelter T3");
    expect(sideContentLabel(sideContentOf(301180)!, en)).toBe("Shining Rift Lv80");
    expect(sideContentLabel(sideContentOf(401121)!, zh)).toBe("资源圣所 1阶");
    expect(sideContentLabel(sideContentOf(501003)!, zh)).toBe("灵魂石祭坛 3阶");
  });

  it("stageTitle: side content by name (even for an old record's colliding code), else the stored code", () => {
    expect(stageTitle("3-14", 402111, en)).toBe("Gold Smelter T1");
    expect(stageTitle("GS-1", 402111, en)).toBe("Gold Smelter T1");
    expect(stageTitle("3-9", 4309, en)).toBe("3-9");
    expect(stageTitle("3-9", null, en)).toBe("3-9");
    expect(stageTitle("?", undefined, en)).toBe("?");
  });
});
