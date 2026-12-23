import { describe, expect, it } from "vitest";
import { classifyQuality, isSkipped, resolveStage } from "../converter/helpers.js";
import { formatStageCode } from "../../shared/stage-code.js";

// The converter side of 1.4.0 side content (shared/side-content): the record code and the count floor.
describe("resolveStage — side-content codes", () => {
  it("replaces the colliding act-stageNo codes (altar tier I is 1-10 on Hell, tier III is P-5)", () => {
    expect(formatStageCode(1, 10)).toBe("1-10");
    expect(resolveStage(1, 10, 501001)).toBe("SA-1");
    expect(resolveStage(23, 5, 501003)).toBe("SA-3");
    expect(resolveStage(3, 13, 401142)).toBe("RS-2");
    expect(resolveStage(3, 14, 402113)).toBe("GS-3");
    expect(resolveStage(3, 11, 301180)).toBe("SR-80");
    expect(resolveStage(3, 12, 302140)).toBe("RR-40");
  });

  it("leaves campaign / Plaguelands / keyless stages on the plain code", () => {
    expect(resolveStage(3, 9, 4309)).toBe("3-9");
    expect(resolveStage(23, 20, 201420)).toBe("P-20");
    expect(resolveStage(3, 9)).toBe("3-9");
    expect(resolveStage(null, null, null)).toBe("?");
  });
});

describe("count floor", () => {
  it("exempts side content from the 15s floor (a 7s rift counts), not campaign stages", () => {
    expect(isSkipped(11, 0, 7, 301180)).toBe(false);
    expect(isSkipped(13, 0, 4, 401143)).toBe(false);
    expect(isSkipped(9, 0, 7, 4309)).toBe(true);
    expect(isSkipped(9, 0, 7)).toBe(true);
  });

  it("still never counts a side-content run that did not succeed", () => {
    const base = { stageNo: 11, stageKey: 301180, clearTime: 0, duration: 7, totalDamage: 531_570, degraded: false };
    expect(classifyQuality({ ...base, status: "success" }).quality).toBe("counted");
    expect(classifyQuality({ ...base, status: "abandoned" }).quality).toBe("skipped");
  });
});
