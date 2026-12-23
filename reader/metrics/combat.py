"""Per-hero damage DEALT and TAKEN from the OPTIONAL in-game combat plugin (mod/TbhMeterCombat, BepInEx).

The reader itself stays READ-ONLY on game memory: it can measure TEAM damage (Σ monster HP drops,
metrics/dps.py) but not who dealt it — that lives only in the transient per-hit DamageInfo (the 1.3.2
read-only attribution experiment failed, held-out R² < 0). The opt-in plugin observes the damage calls
inside the game (Monster.hal = dealt, Hero.hal = taken) and writes CUMULATIVE per-hero counters to
~/tbh-meter-mod/combat.json every 250 ms (1 s before plugin 0.5.1; validated live: its dealt total matched this reader's team
damage at ratio 1.000). Here we only READ that FILE and diff two snapshots for a run window — pure
functions, no memory reads.

Absent plugin / stale file / another game process / plugin restarted mid-run → None, and every consumer
degrades (no per-hero data), exactly like an older reader."""

import json
import os
import time

COMBAT_PATH = os.path.join(os.path.expanduser("~"), "tbh-meter-mod", "combat.json")
FORMAT_VERSION = 1          # mod/TbhMeterCombat Plugin.FormatVersion
STALE_MS = 5000             # the plugin rewrites every 250 ms (1 s pre-0.5.1); older than this = game closed / plugin idle
_NUMS = ("damage", "hits", "crits", "crit_damage", "base_attack_damage")
_BREAKDOWNS = ("by_type", "by_attribute")   # EDamageType flag combo / EDamageAttribute → damage
_EPS = 1e-6                                 # float noise tolerance when diffing


def _hero_entry(v):
    """One plugin accumulator → {num fields as float, by_type/by_attribute as {int: float}}."""
    out = {f: float(v.get(f) or 0) for f in _NUMS}
    for b in _BREAKDOWNS:
        out[b] = {int(k): float(x or 0) for k, x in (v.get(b) or {}).items()}
    return out


def _hero_map(section):
    out = {}
    for k, v in (section or {}).items():
        hk = int(k)
        if hk > 0 and isinstance(v, dict):
            out[hk] = _hero_entry(v)
    return out


def _stage_map(section):
    """`stages` section (plugin ≥0.6.0) → {stageKey: {heroKey: entry}}; None when the plugin predates it."""
    if not isinstance(section, dict):
        return None
    out = {}
    for k, v in section.items():
        try:
            sk = int(k)
        except (TypeError, ValueError):
            continue
        if sk > 0 and isinstance(v, dict):
            out[sk] = _hero_map(v.get("heroes"))
    return out


def read_combat(path=COMBAT_PATH, pid=None, now_ms=None):
    """Validated snapshot {"started": ms, "ts": ms (when the plugin took it), "total": float, "heroes": {heroKey: entry}, "taken": {heroKey: entry},
    "stages": {stageKey: {heroKey: entry}} | None} (entry = damage/hits/crits/crit_damage/base_attack_damage +
    by_type/by_attribute; `stages` None for a pre-0.6.0 plugin) or None. Rejected:
    missing/unreadable/malformed file, a format other than FORMAT_VERSION, a stale `ts`, or a `pid` that isn't
    the attached game's (a leftover from an earlier session). `taken` is {} for a pre-0.4 plugin. Never raises."""
    try:
        doc = _load(path)
        if not isinstance(doc, dict) or doc.get("v") != FORMAT_VERSION:
            return None
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        ts = doc.get("ts")
        if not isinstance(ts, (int, float)) or now_ms - ts > STALE_MS:
            return None
        if pid is not None and doc.get("pid") not in (None, pid):
            return None
        return {"started": doc.get("started"), "ts": ts, "total": float((doc.get("total") or {}).get("damage") or 0),
                "heroes": _hero_map(doc.get("heroes")), "taken": _hero_map(doc.get("taken")),
                "stages": _stage_map(doc.get("stages"))}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


BOUNDARY_WAIT_S = 0.6   # > one plugin write period (250 ms) + a skipped tick; the close waits at most this


def read_combat_after(t_ms, pid=None, path=COMBAT_PATH, timeout_s=BOUNDARY_WAIT_S, poll_s=0.05,
                      clock=time.time, sleep=time.sleep):
    """The run-BOUNDARY snapshot: the first one the plugin took at/after `t_ms` (the moment the reader closed
    the run). Every hit of the closing run happened before the close was detected, so it is in this snapshot —
    the one read AT the close could be up to a write period old and miss the run's last hits (live 1.4.3:
    a back-to-back replay of the same stage kept 89% and handed the rest to the next run). The closing run
    ends and the next run starts on this SAME snapshot, so every hit is counted exactly once.
    Waits at most `timeout_s` (then the newest snapshot read); None at once without a running plugin."""
    snap = read_combat(path, pid=pid)
    deadline = clock() + timeout_s
    while snap is not None and snap["ts"] < t_ms and clock() < deadline:
        sleep(poll_s)
        snap = read_combat(path, pid=pid) or snap
    return snap


def _load(path):
    """Parse the file, retrying ONCE after a brief pause on an OS error: the plugin replaces it (tmp + rename)
    4x a second, and a read that lands on the rename fails transiently on Windows — without the retry that
    run's close would read None and lose its per-hero damage. A second failure propagates (= absent)."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        time.sleep(_RETRY_S)
        with open(path, encoding="utf-8") as f:
            return json.load(f)


_RETRY_S = 0.02


def _diff(start_map, now_map):
    """Per-hero window delta between two _hero_map sections; heroes with no damage in the window are omitted.
    None when any counter went DOWN (a reset the `started` check didn't catch)."""
    out = {}
    for hk, cur in now_map.items():
        base = start_map.get(hk) or {}
        d = {f: cur[f] - base.get(f, 0.0) for f in _NUMS}
        if any(v < -_EPS for v in d.values()):
            return None
        if d["damage"] <= _EPS:
            continue
        entry = {"damage": round(d["damage"], 2), "hits": int(round(d["hits"])), "crits": int(round(d["crits"])),
                 "crit_damage": round(d["crit_damage"], 2), "base_attack_damage": round(d["base_attack_damage"], 2)}
        for b in _BREAKDOWNS:
            bb = (base.get(b) or {})
            parts = {}
            for k, v in cur[b].items():
                dv = v - bb.get(k, 0.0)
                if dv < -_EPS:
                    return None
                if dv > _EPS:
                    parts[str(k)] = round(dv, 2)
            entry[b] = parts
        out[hk] = entry
    return out


def _window(start, now, section):
    if not start or not now or start.get("started") != now.get("started"):
        return None
    return _diff(start.get(section) or {}, now.get(section) or {})


def _staged(start, now):
    return bool(start and now and start.get("stages") is not None and now.get("stages") is not None)


def run_damage(start, now, stage_key=None):
    """Damage DEALT per hero between two read_combat snapshots: {heroKey: {damage, hits, crits, crit_damage,
    base_attack_damage, by_type: {"<flags>": dmg}, by_attribute: {"<attr>": dmg}}}. None when either snapshot
    is missing or the plugin restarted in between (`started` differs → counters reset).

    With `stage_key` and a plugin ≥0.6.0 on BOTH snapshots, only damage to THAT stage's monsters counts —
    so hits on the next run's (other-stage) monsters can't leak in, and hits this run made but the plugin had
    not written yet can't leak OUT into the next run. Otherwise the all-stage counters, as before."""
    if stage_key is not None and _staged(start, now):
        return run_damage_staged(start, now, stage_key)
    return _window(start, now, "heroes")


def run_damage_staged(start, now, stage_key):
    """run_damage restricted to one stage, or None when either snapshot lacks per-stage counters (plugin
    <0.6.0) — the caller then keeps what it had. A stage absent from a snapshot = no damage there yet."""
    if not _staged(start, now) or start.get("started") != now.get("started"):
        return None
    return _diff(start["stages"].get(stage_key) or {}, now["stages"].get(stage_key) or {})


def run_taken(start, now):
    """Damage TAKEN per victim hero over the same window (same shape as run_damage). Empty {} with a pre-0.4
    plugin (no `taken` section); None under the same conditions as run_damage."""
    return _window(start, now, "taken")
