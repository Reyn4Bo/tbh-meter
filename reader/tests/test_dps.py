"""Tests for metrics/dps.py — DpsTracker.

The tracker measures damage from the HP DROP of monsters. Cases covered:
  - a new monster registers no damage
  - an HP drop counts as damage
  - an HP increase (heal / reused addr) is ignored
  - a vanished monster = final blow (remaining HP)
  - the sliding window expires old samples
  - total_damage accumulates correctly
  - alive counts mobs alive in the tick
  - reset clears everything
"""

import pytest

from metrics.dps import DpsTracker

# Convenience helpers
def mob(addr, hp, hp_max=100.0):
    return (addr, hp, hp_max)


class TestDpsTrackerInitialState:
    def test_total_damage_starts_zero(self):
        t = DpsTracker()
        assert t.total_damage == 0.0

    def test_alive_starts_zero(self):
        t = DpsTracker()
        assert t.alive == 0

    def test_dps_starts_zero(self):
        t = DpsTracker()
        assert t.dps(0.0) == 0.0

    def test_peak_starts_zero(self):
        t = DpsTracker()
        assert t.peak_dps == 0.0


class TestDpsTrackerDamage:
    def test_new_monster_registers_no_damage(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        assert t.total_damage == 0.0

    def test_hp_drop_counts_as_damage(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 60.0)], timestamp=0.1)
        assert t.total_damage == pytest.approx(40.0)

    def test_hp_increase_ignored(self):
        """A heal or reused address must not count as damage."""
        t = DpsTracker()
        t.update([mob(1, 50.0)], timestamp=0.0)
        t.update([mob(1, 80.0)], timestamp=0.1)  # HP went up — ignore
        assert t.total_damage == 0.0

    def test_monster_death_adds_remaining_hp(self):
        """Mob vanished from the list with 30 HP remaining → 30 damage (final blow)."""
        t = DpsTracker()
        t.update([mob(1, 30.0)], timestamp=0.0)
        t.update([], timestamp=0.1)              # mob died
        assert t.total_damage == pytest.approx(30.0)

    def test_multiple_monsters_sum_damage(self):
        t = DpsTracker()
        t.update([mob(1, 100.0), mob(2, 200.0)], timestamp=0.0)
        t.update([mob(1, 70.0), mob(2, 150.0)], timestamp=0.1)
        assert t.total_damage == pytest.approx(80.0)

    def test_zero_hp_monsters_ignored(self):
        """A monster with HP=0 is not tracked (already dead in the pool)."""
        t = DpsTracker()
        t.update([mob(1, 0.0)], timestamp=0.0)
        t.update([mob(1, 0.0)], timestamp=0.1)
        assert t.total_damage == 0.0
        assert t.alive == 0

    def test_none_hp_ignored(self):
        t = DpsTracker()
        t.update([mob(1, None)], timestamp=0.0)
        assert t.total_damage == 0.0

    def test_damage_accumulates_across_ticks(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 80.0)], timestamp=0.1)  # +20
        t.update([mob(1, 50.0)], timestamp=0.2)  # +30
        t.update([mob(1, 10.0)], timestamp=0.3)  # +40
        assert t.total_damage == pytest.approx(90.0)


class TestDpsTrackerAlive:
    def test_alive_reflects_current_monsters(self):
        t = DpsTracker()
        t.update([mob(1, 100.0), mob(2, 80.0)], timestamp=0.0)
        assert t.alive == 2

    def test_alive_decreases_when_monster_dies(self):
        t = DpsTracker()
        t.update([mob(1, 100.0), mob(2, 80.0)], timestamp=0.0)
        t.update([mob(1, 90.0)], timestamp=0.1)  # mob 2 died
        assert t.alive == 1

    def test_alive_zero_with_no_monsters(self):
        t = DpsTracker()
        t.update([], timestamp=0.0)
        assert t.alive == 0


class TestDpsTrackerWindow:
    def test_dps_reflects_damage_in_window(self):
        window = 5.0
        t = DpsTracker(window_seconds=window)
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 50.0)], timestamp=1.0)  # 50 damage
        # dps = 50 / 5 = 10/s
        assert t.dps(1.0) == pytest.approx(10.0)

    def test_old_damage_expires_from_window(self):
        window = 2.0
        t = DpsTracker(window_seconds=window)
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 50.0)], timestamp=0.5)  # 50 damage at t=0.5
        # At t=3.0 the sample has expired (0.5 < 3.0 - 2.0)
        assert t.dps(3.0) == pytest.approx(0.0)

    def test_total_damage_not_affected_by_window_expiry(self):
        """total_damage is cumulative for the run; it does not drop when the window expires."""
        t = DpsTracker(window_seconds=1.0)
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 50.0)], timestamp=0.5)   # 50 damage
        _ = t.dps(10.0)                             # window expired
        assert t.total_damage == pytest.approx(50.0)


class TestDpsTrackerReset:
    def test_reset_clears_damage(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 50.0)], timestamp=0.1)
        t.reset()
        assert t.total_damage == 0.0

    def test_reset_clears_alive(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.reset()
        # After reset, no monster is known; the next tick registers it as new
        t.update([mob(1, 100.0)], timestamp=0.1)
        assert t.total_damage == 0.0  # new monster, no damage

    def test_reset_clears_peak(self):
        t = DpsTracker()
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 0.0)], timestamp=0.1)
        assert t.peak_dps > 0.0
        t.reset()
        assert t.peak_dps == 0.0


class TestDpsTrackerPeak:
    def test_peak_not_overwritten_by_lower_dps(self):
        """Peak DPS must sit EXACTLY at the historical maximum.

        Flow: a spike of 100 damage (DPS=50/s), then a weaker round of 10 damage
        (DPS=5/s). The peak must stay at 50 — neither drop (reset) nor rise (wrong calc).
        Use == instead of >= to flag any deviation in either direction.
        """
        window = 2.0
        t = DpsTracker(window_seconds=window)
        # Round 1: mob spawn + immediate death → 100 damage, DPS = 100/2 = 50/s
        t.update([mob(1, 100.0)], timestamp=0.0)
        t.update([mob(1, 0.0)], timestamp=0.0)   # hp=0 → skipped in current; prev_hp=100 → final blow
        peak_after_spike = t.peak_dps
        assert peak_after_spike == pytest.approx(50.0)   # sanity: spike recorded

        # Round 2: old window expired (t=5 > window=2), only 10 damage → DPS = 5/s
        t.update([mob(2, 10.0)], timestamp=5.0)
        t.update([mob(2, 0.0)], timestamp=5.0)
        # peak must not change: 5/s < 50/s
        assert t.peak_dps == pytest.approx(peak_after_spike)


class TestDpsTrackerRespawn:
    """The ONLY live monster swapped in one tick for an identical untouched one = a stage re-spawn, not a
    kill (live 1.4.0: the Resource Sanctuary boss re-spawned when the stage initialised after it appeared,
    and the reader credited its full HP twice — 59.67M vs the combat plugin's 30.15M)."""

    BOSS = 29_520_316.0

    def test_lone_full_hp_swap_is_not_a_kill(self):
        t = DpsTracker()
        t.update([mob(1, self.BOSS, self.BOSS)], timestamp=0.0)
        t.update([mob(2, self.BOSS, self.BOSS)], timestamp=0.1)   # replaced, untouched
        assert t.total_damage == 0.0
        t.update([], timestamp=1.0)                                # the real kill
        assert t.total_damage == pytest.approx(self.BOSS)

    def test_damaged_monster_leaving_is_still_a_kill(self):
        t = DpsTracker()
        t.update([mob(1, self.BOSS, self.BOSS)], timestamp=0.0)
        t.update([mob(1, 100.0, self.BOSS)], timestamp=0.1)
        t.update([mob(2, self.BOSS, self.BOSS)], timestamp=0.2)   # old one died, next one spawned
        assert t.total_damage == pytest.approx(self.BOSS)

    def test_different_max_hp_is_still_a_kill(self):
        t = DpsTracker()
        t.update([mob(1, 50.0, 50.0)], timestamp=0.0)
        t.update([mob(2, 80.0, 80.0)], timestamp=0.1)
        assert t.total_damage == pytest.approx(50.0)

    def test_horde_one_shot_with_a_spawn_is_still_a_kill(self):
        # several mobs alive: the swap rule never applies, a one-shot mob is credited
        t = DpsTracker()
        t.update([mob(1, 100.0), mob(2, 100.0)], timestamp=0.0)
        t.update([mob(2, 100.0), mob(3, 100.0)], timestamp=0.1)
        assert t.total_damage == pytest.approx(100.0)


class TestDpsTrackerKillVsDespawn:
    """With the stage kill counter, a vanished monster is a kill only when a counter increment pairs with it
    (MATCH_S, either order). Live 1.4.3: leaving a campaign stage despawned 20 untouched mobs and the reader
    credited 657K to a 2 s run that earned 0 gold (the combat plugin saw 0 damage)."""

    def _wave(self, t, n, hp=100.0, kills=0, ts=0.0):
        t.update([mob(i, hp) for i in range(n)], timestamp=ts, kills=kills)

    def test_paired_kills_are_credited(self):
        t = DpsTracker()
        self._wave(t, 3, kills=10)
        t.update([mob(2, 100.0)], timestamp=0.1, kills=12)
        assert t.total_damage == 200.0 and t.kills == 2

    def test_counter_a_tick_early_still_pairs(self):
        t = DpsTracker()
        self._wave(t, 2, kills=10)
        t.update([mob(0, 100.0), mob(1, 100.0)], timestamp=0.05, kills=11)   # counter first
        t.update([mob(1, 100.0)], timestamp=0.10, kills=11)                  # vanish next tick
        assert t.total_damage == 100.0 and t.kills == 1

    def test_counter_a_tick_late_still_pairs(self):
        t = DpsTracker()
        self._wave(t, 2, kills=10)
        t.update([mob(1, 100.0)], timestamp=0.05, kills=10)                  # vanish first
        assert t.total_damage == 0.0
        t.update([mob(1, 100.0)], timestamp=0.10, kills=11)                  # counter next tick
        assert t.total_damage == 100.0 and t.kills == 1

    def test_despawn_on_stage_switch_is_not_a_kill(self):
        t = DpsTracker()
        self._wave(t, 20, kills=3)
        t.update([], timestamp=0.1, kills=0)          # everything gone, counter reset (switch)
        t.update([], timestamp=1.0, kills=0)
        assert t.total_damage == 0.0 and t.kills == 0

    def test_late_increment_cannot_claim_an_old_despawn(self):
        t = DpsTracker()
        self._wave(t, 2, kills=0)
        t.update([], timestamp=0.1, kills=0)          # despawned
        t.update([], timestamp=1.0, kills=1)          # an unrelated kill much later
        assert t.total_damage == 0.0

    def test_success_close_credits_the_boss_left_unpaired_by_the_reset(self):
        # live 4309 clear: the 597,901-HP boss vanished at full HP on the tick the counter went 588 → 0
        t = DpsTracker()
        t.update([mob(9, 597_901.0, 597_901.0)], timestamp=0.0, kills=588)
        t.update([], timestamp=0.05, kills=0)
        assert t.total_damage == 0.0
        assert t.confirm_close(timestamp=0.3) == 597_901.0
        assert t.total_damage == 597_901.0 and t.kills == 1
        assert t.confirm_close(timestamp=0.4) == 0.0                         # only once

    def test_success_close_credits_only_the_biggest_of_the_group(self):
        t = DpsTracker()
        t.update([mob(9, 500.0, 1000.0), mob(1, 50.0), mob(2, 50.0)], timestamp=0.0, kills=40)
        t.update([], timestamp=0.05, kills=0)        # boss + 2 adds gone with the reset
        assert t.confirm_close(timestamp=0.2) == 500.0

    def test_confirm_ignores_paired_or_stale_groups(self):
        t = DpsTracker()
        self._wave(t, 1, kills=5)
        t.update([], timestamp=0.1, kills=6)         # paired normally
        assert t.confirm_close(timestamp=0.2) == 0.0
        t2 = DpsTracker()
        self._wave(t2, 1, kills=5)
        t2.update([], timestamp=0.1, kills=5)        # unpaired...
        assert t2.confirm_close(timestamp=5.0) == 0.0   # ...but far too old for this close

    def test_no_counter_credits_every_vanish(self):
        # side content passes kills=None (its counter stays 0): the sanctuary boss must still count
        t = DpsTracker()
        t.update([mob(1, 29_520_316.0, 29_520_316.0)], timestamp=0.0, kills=None)
        t.update([], timestamp=0.1, kills=None)
        assert t.total_damage == 29_520_316.0 and t.kills == 1

    def test_first_tick_with_a_counter_does_not_gate(self):
        t = DpsTracker()
        self._wave(t, 2, kills=None)
        t.update([mob(1, 100.0)], timestamp=0.1, kills=7)   # no previous counter → can't pair → kill
        assert t.total_damage == 100.0

    def test_reset_clears_pairing_state(self):
        t = DpsTracker()
        self._wave(t, 2, kills=1)
        t.update([], timestamp=0.1, kills=1)
        t.reset()
        assert t.kills == 0 and t.confirm_close(timestamp=0.2) == 0.0
