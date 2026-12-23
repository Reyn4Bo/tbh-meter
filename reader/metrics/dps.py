"""DPS measured from monsters' HP DROP — the meter's headline number.

Idea: each tick, read every live monster's HP. How much HP fell since the
previous tick IS the damage dealt. Sum that over a sliding window -> DPS.

Cases handled:
  - new monster (not seen before): record it, count no damage.
  - HP went up (heal, or address reused from the pool by a new monster):
    ignore, don't count as damage.
  - monster gone from the list (died): count its remaining HP as the killing blow.
  - the ONLY live monster swapped in one tick for a new one with the same max HP, both untouched at
    full HP: the stage re-spawned it (live 1.4.0: the Resource Sanctuary boss when the stage
    initialises after it appeared) — not a kill, so no killing blow (it doubled the run's damage).
  - KILL vs DESPAWN (pass `kills` = the stage's kill counter, StageManager STAGE_KILLS): a monster also
    leaves the list when the stage is LEFT (switch to another stage, party wipe) — its HP was never
    dealt. With the counter, a vanished monster is credited only when a counter increment pairs with
    it within MATCH_S (live 1.4.3, 2 min of campaign at ~20 Hz: 601 vanished vs +600 on the counter,
    every pair at most one tick apart; a switch out of a campaign stage credited 20 untouched mobs →
    a 2 s run showed 657K damage and 0 gold). Two exceptions: the counter RESETS on the clear tick, so
    the boss leaves unpaired — a SUCCESS close credits the biggest monster of the last unpaired group
    (confirm_close); and side content doesn't count kills at all (counter stays 0) — the caller then
    passes kills=None and every vanish is a kill, as before.
"""

from shared.utils import RollingWindow, now

MATCH_S = 0.3     # a counter increment and its monster's vanish land at most a tick apart (~0.1 s); margin
CONFIRM_S = 1.5   # a success close credits the last unpaired vanish group only if it is this recent


class DpsTracker:
    def __init__(self, window_seconds: float = 5.0):
        self._window = RollingWindow(window_seconds)
        self._last_hp: dict[int, float] = {}   # monster addr -> last HP seen
        self._last_max: dict[int, float] = {}  # monster addr -> its max HP (for the respawn check)
        self.total_damage: float = 0.0         # run accumulator
        self.peak_dps: float = 0.0
        self.alive: int = 0                     # mobs alive on the last tick
        self.kills: int = 0                     # monsters credited with a killing blow this run
        self._last_kills: int | None = None     # kill counter on the previous tick (None = not gating)
        self._budget: list[float] = []          # timestamps of counter increments not yet paired
        self._held: list[dict] = []             # vanished monsters not yet paired (oldest first)
        self._last_group: list[dict] = []       # the most recent tick's vanished monsters (for confirm_close)

    def update(self, monsters, timestamp: float | None = None, kills: int | None = None) -> None:
        """`monsters` = iterable of (addr, current_hp, hp_max) tuples for the live mobs
        (see game.models.live_monsters). hp_max feeds the respawn check (_respawned) and confirm_close.
        `kills` = the stage kill counter (None = unknown / side content → every vanish is a kill)."""
        ts = now() if timestamp is None else timestamp

        current: dict[int, float] = {}
        cur_max: dict[int, float] = {}
        damage = 0.0

        for addr, hp, *rest in monsters:
            if hp is None or hp <= 0:
                continue
            current[addr] = hp
            cur_max[addr] = rest[0] if rest else None
            prev = self._last_hp.get(addr)
            if prev is not None and hp < prev:
                damage += (prev - hp)   # took damage

        # monsters gone since the previous tick = died -> killing blow (unless it was a respawn, or a despawn)
        gone = []
        if not self._respawned(current, cur_max):
            gone = [{"ts": ts, "hp": prev_hp, "max": self._last_max.get(addr) or 0.0, "done": False}
                    for addr, prev_hp in self._last_hp.items() if addr not in current and prev_hp > 0]
        damage += self._settle(gone, ts, kills)

        self._last_hp = current
        self._last_max = cur_max
        self.alive = len(current)
        if damage > 0:
            self._window.add(damage, ts)
            self.total_damage += damage

        dps = self.dps(ts)
        if dps > self.peak_dps:
            self.peak_dps = dps

    def _credit(self, entry) -> float:
        entry["done"] = True
        self.kills += 1
        return entry["hp"]

    def _settle(self, gone, ts, kills) -> float:
        """Killing-blow HP to credit this tick. Without a usable counter (None now or on the previous tick)
        every vanish is a kill; with one, vanishes pair with counter increments (MATCH_S, either order)."""
        last, self._last_kills = self._last_kills, kills
        if kills is None or last is None:
            self._budget.clear()
            self._held.clear()
            self._last_group = []
            return sum(self._credit(g) for g in gone)
        dk = kills - last
        incr = dk if dk >= 0 else kills          # a drop = reset (clear/switch/reload): count since the reset
        self._budget = [t for t in self._budget if ts - t <= MATCH_S] + [ts] * incr
        self._held = [h for h in self._held if ts - h["ts"] <= MATCH_S] + gone
        if gone:
            self._last_group = gone
        credited = 0.0
        while self._budget and self._held:
            self._budget.pop(0)
            credited += self._credit(self._held.pop(0))
        return credited

    def confirm_close(self, timestamp: float | None = None) -> float:
        """A SUCCESS close: the stage's last kill (the boss) can leave unpaired because the counter resets on
        the same tick — credit the biggest still-unpaired monster of the last vanish group, if recent.
        Returns the HP credited (0 when there is nothing to confirm)."""
        ts = now() if timestamp is None else timestamp
        group = [g for g in self._last_group if not g["done"] and ts - g["ts"] <= CONFIRM_S]
        self._last_group = []
        if not group:
            return 0.0
        hp = self._credit(max(group, key=lambda g: (g["max"], g["hp"])))
        self._held = [h for h in self._held if not h["done"]]
        self._window.add(hp, ts)
        self.total_damage += hp
        return hp

    def _respawned(self, current, cur_max) -> bool:
        """True when the previous tick's ONLY monster left and exactly one new monster came in, both at
        full HP with the same max HP — the stage replaced it, nobody killed it. Narrow on purpose: a
        horde tick (several mobs alive, or several spawning) never matches, so a real one-shot kill is
        never swallowed there."""
        if len(self._last_hp) != 1 or len(current) != 1:
            return False
        (old, old_hp), = self._last_hp.items()
        (new, new_hp), = current.items()
        old_max, new_max = self._last_max.get(old), cur_max.get(new)
        return (old != new and old_max is not None and old_max > 0 and old_max == new_max
                and old_hp >= old_max and new_hp >= new_max)

    def dps(self, timestamp: float | None = None) -> float:
        """Smoothed DPS (damage in the window / window size)."""
        return self._window.rate_per_second(timestamp)

    def reset(self) -> None:
        """Zero out (e.g. on stage change / splitting per run). The meter prefers to instantiate
        a fresh DpsTracker per run, but this covers in-place reuse."""
        self._window.reset()
        self._last_hp.clear()
        self._last_max.clear()
        self.total_damage = 0.0
        self.peak_dps = 0.0
        self.alive = 0
        self.kills = 0
        self._last_kills = None
        self._budget.clear()
        self._held.clear()
        self._last_group = []
