---
type: invariant
description: "Run lifecycle: the reader INFERS start/end from memory (LogManager's LOG_LIST grows; closes on StageClearLog/StageFailedLog matched by KLASS-POINTER) — boundary detection is ITS job — and emits EVERY run to raw/<id>.json. The skip (<30s exc. stage 10) and partial (success w/ capture <95% OR damage<=0) predicates became the accounting SPEC applied by the CONVERTER (app); the reader no longer drops (skip ≠ vanish). SUCCESS only delays the WRITE by PENDING_CLOSE_GRACE (pending-close) to absorb the boss box the game logs ~0.6s AFTER the clear — otherwise the chest landed in the NEXT run. SIDE CONTENT (1.4.0 rifts/dungeons/altar) writes no clear/fail log: its run ends as success on the save's reward RECEIPT (pendingExtraDungeonReward), which also carries the Gold Smelter's gold."
symptoms:
  - "run does not close"
  - "run does not appear"
  - "run skipped"
  - "x-10"
  - "stage 10 boss"
  - "partial capture"
  - "partial dropped"
  - "run does not count"
  - "short run"
  - "chest in wrong run"
  - "blue chest in abandoned run"
  - "boss box wrong run"
  - "chest credited to next run"
  - "drop after clear"
  - "rift abandoned"
  - "dungeon abandoned"
  - "side content"
  - "gold smelter gold 0"
  - "sanctuary run split"
code_anchors:
  - meter_windows.py::new_run
  - meter_windows.py::close_run
  - meter_windows.py::_should_skip_run
  - meter_windows.py::_is_partial
  - meter_windows.py::PARTIAL_CAPTURE_MIN
  - meter_windows.py::PENDING_CLOSE_GRACE
  - meter_windows.py::TRAILING_BOX_TIERS
  - meter_windows.py::_new_pending
  - meter_windows.py::flush_pending
  - meter_windows.py::_box_belongs_to_pending
  - meter_windows.py::_absorb_drop
  - meter_windows.py::_refresh_pending_damage
  - metrics/combat.py::read_combat_after
  - meter_windows.py::_drop_counts
  - meter_windows.py::LogScanCursor
  - config/offsets.py::LogManager.LOG_LIST
  - meter_windows.py::_side_switch_in_grace
  - meter_windows.py::_switch_outcome
  - meter_windows.py::_kill_gain
  - game/side_content.py::is_side_content
  - game/side_content.py::read_reward_receipt
  - game/side_content.py::ReceiptWatcher
  - game/save.py::save_stage_key
  - config/offsets.py::PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD
asserts:
  - meter_windows.PARTIAL_CAPTURE_MIN == 0.95
  - meter_windows.PENDING_CLOSE_GRACE == 3.0
  - game.side_content.SIDE_CONTENT_KEY_MIN == 300000
guarded_by:
  - tests/test_run_lifecycle_predicates.py::TestShouldSkipRun::test_stage_x10_under_30s_is_kept
  - tests/test_run_lifecycle_predicates.py::TestIsPartial::test_zero_damage_success_is_always_partial
  - tests/test_run_lifecycle_predicates.py::TestBoxBelongsToPending::test_boss_box_with_pending_goes_to_pending
  - tests/test_meter_windows.py::TestNewPending::test_deadline_is_now_plus_grace
  - tests/test_meter_windows.py::TestFlushPendingRec::test_flushed_json_contains_absorbed_boxes
  - tests/test_raw_record.py::test_absorbed_boss_box_lands_inside_drops_envelope_without_shape_change
  - tests/test_log_scan.py::TestCapRotation::test_rotation_with_size_pinned_detects_new_tail_entry
  - tests/test_log_scan.py::TestClearThenBoxOrderingAcrossRotation::test_clear_then_box_separate_rotated_ticks
  - tests/test_side_content.py::TestKeyRange::test_range_matches_every_stage_type_in_game_data
  - tests/test_side_content.py::TestReceiptWatcher::test_fires_once_per_payout
  - tests/test_side_content.py::TestSaveStageKey::test_side_key_is_refused
  - tests/test_run_lifecycle_predicates.py::TestSideSwitchInGrace::test_farm_into_side_content_after_kills_closes
  - tests/test_run_lifecycle_predicates.py::TestSwitchOutcome::test_altar_boss_killed_is_success
---

# Run lifecycle

A **run** is one stage attempt. The reader gets no "started/ended" event: it
**infers the lifecycle from memory**, watching the game's log list every tick.

## Boundary: new LogManager.LOG_LIST entries (tracked by OBJECT POINTER, rotation-aware)

Each tick the loop reads `LogManager.LOG_LIST` (the "bible" `offsets.py` marks this offset as the
*run boundary*) and asks `LogScanCursor` for the **NEW entries** since the previous tick; it then
looks at each one's **klass-pointer** (the entry's first qword = pointer to its class). These new
entries carry the terminal events — there is no separate "start" signal: the next run simply begins
when the previous one closes.

**Identity is the entry's OBJECT POINTER, never its index.** The list is **capped at 2000** (see
[[invariants/log-event-detection]] / `metrics/events.py`); once full the game evicts from the **HEAD**
to stay at the cap, so absolute indices shift DOWN on every append. The original absolute-index cursor
(`[last_size, size)`, fired only while `size` grew) desynced PERMANENTLY at saturation: with `size`
pinned at the cap it never fired again, so every `StageClearLog` was missed — runs closed only via the
`abandoned` path (`clear_time=0`) and one open run accrued several stages (live `mobs` far above the
stage total). A reader/game **restart did NOT fix it** (the game process keeps the saturated list; an
index cursor just re-seeds to the cap). `LogScanCursor` instead tracks the last-processed entry by its
heap pointer: each tick it scans the tail backward, collecting unseen pointers and stopping at the first
already-seen one (bounded per tick by the scan cap), so head-eviction can't desync it and a tail append
is detected even when `size` never changes. `seed()` establishes the baseline at attach/re-attach
WITHOUT replaying the pre-existing backlog. The cursor yields **oldest→newest**, which is what the
pending-close below relies on (the `StageClearLog` is processed BEFORE its trailing boss `GetBoxLog`).

## End: StageClearLog (success) / StageFailedLog (fail) by klass-pointer

The close is decided by comparing the new entry's klass-pointer against `sc_class` /
`sf_class` (resolved once for `StageClearLog` and `StageFailedLog`):

- klass == `sc_class` → `close_run("success", ...)` — reads `CLEAR_TIME` from the log.
- klass == `sf_class` → `close_run("fail", ...)` — reads current/total wave from the log.

(The same entries also carry `GetBoxLog`/`HeroDieLog`/`ResurrectionLog`, matched by the
same klass-pointer pattern.) There is also a third
outcome — `close_run("abandoned", ...)` — when the stage reloads (the per-stage kill counter `StageManager.STAGE_KILLS` drops and no clear/fail log explains it within `STAGE_RELOAD_CONFIRM` — `StageReloadDetector`; 1.3.2 deleted the old `DeadMonsterUnit` signal, and the new counter ALSO resets on a clear, hence the debounce) or the
player switches stage without clearing/failing, once past the initial grace window.

## Side content (1.4.0): end on the reward RECEIPT, not a log

Shining/Radiant Rifts, the Resource Sanctuary, the Gold Smelter and the Soulstone Altar write **no**
`StageClearLog`/`StageFailedLog` (live 1.4.0). Every one of them used to close `abandoned` on the switch
back to the campaign. What the game DOES write is a reward receipt in the save,
`PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD` (`ExtraDungeonRewardReceipt`): NULL while idle, set the
instant the side stage pays out, cleared ~0.5s later. `ReceiptWatcher` turns it into one event per
payout (by object pointer; seeded at attach/re-attach so a pending receipt is not replayed), and the loop
closes the open run as **success** when the receipt names the run's stage (`read_reward_receipt` only
returns side-content keys). A receipt naming another stage is logged and ignored — the switch closes
that run as before. A side run that ends with no receipt (left early / timed out with no payout) still
closes `abandoned` on the switch — with one exception:

- **The Soulstone Altar (GUILDBOSS) pays no receipt** (live 1.4.0: no log, no receipt, the save's stage key
  never changes). Its only trace of a win is `StageManager.STAGE_KILLS` ticking 0→1 when the boss dies.
  The loop counts kill-counter increments while a side stage is the run's live stage (`_kill_gain` into
  the run's `side_kills`), and `_switch_outcome` closes the switch as `success` when that count reached
  the stage total. A boss that only despawns never ticks the counter → still `abandoned`. (The sanctuary
  and smelter never tick it at all; the rifts do, as a fallback if their receipt is missed.)

- **Gold.** The Gold Smelter pays its gold straight to the wallet, OUTSIDE the combat-gold aggregate
  (combat gold is flat for the whole smelter run), so `close_run` adds the receipt's `GOLD` on top of
  the combat delta. The other kinds pay 0 there; their gold drops through combat as usual.
- **The payout is recorded**: the raw record's `reward` field carries the receipt (stage, box key, box count,
  gold) — `ok(None)` on every other run. The boxes it paid are not in any `GetBoxLog`, so this is the only
  place they exist; the app shows them as the run's chests.
- **The stale key.** 1.4.0 sets `CommonSaveData.CURRENT_STAGE_KEY` to the side stage on payout and leaves
  it there back on the campaign, so `save_stage_key` refuses side keys and, after a receipt close, the
  loop re-learns the stage from live monsters only (`cur_key = None`). Without this the next run adopted
  the finished side stage and closed as a 0-damage phantom.
- **Entering side content inside the adopt grace.** Back from one dungeon and straight into the next, the
  campaign run is still inside its 3s grace, where a new key just replaces the old one.
  `_side_switch_in_grace` closes the old run instead — with the same `_switch_outcome` as a normal
  switch, so a 0.6s altar kill that leaves inside its own grace is still a success (live 1.4.2) — (only for side content, only once it killed
  something — a campaign auto-advance keeps the old behaviour). The kill-counter reset a stage change
  causes is `cancel()`led on every switch (inside the grace or not), so it can't confirm as a manual
  restart 1.5s later and split the side run.
- **Which keys are side content.** The catalog carries no stage TYPE (adding it would change the calib
  shape), so `is_side_content` is a key range (`SIDE_CONTENT_KEY_MIN`..`SIDE_CONTENT_KEY_MAX`). A test
  checks it against every stage type in `data/json/stages.json`: it fails if a game update moves a type
  across the line.

## Pending-close: the boss box arrives AFTER the clear (only the success WRITE is delayed)

Proven live (1.00.11): the game logs the **boss chest** (`GetBoxLog` with `MONSTER_TYPE` in
`TRAILING_BOX_TIERS` — StageBoss/ActBoss) **~0.6s AFTER the `StageClearLog`**, in a SEPARATE
growth of the `LOG_LIST`. Since the close had already reset `R`, the chest landed in the **NEXT**
run — invisible while grinding the same stage, glaring when the next one was abandoned (blue chest
in a 0s "invalid" run, and the real clear with no drop).

The rule: **the close does NOT wait** — reads, metrics, `ts_ms` (the identity) and
`new_run()` happen at the close, as always (delaying the close would leak the next run's first
seconds into the record on auto-replay, worse than the bug). What changes is that a `success`
close **does not write the file right away**: the record stays PENDING for up to
`PENDING_CLOSE_GRACE` and any boss `GetBoxLog` that arrives in the meantime (even in the SAME
batch of entries) is absorbed into it (`_box_belongs_to_pending` routes; `_absorb_drop` mutates
the value INSIDE the drops envelope — `build_raw_record` doesn't copy the list, so that's what
goes out in the JSON). A gray (mob, tier `Monster`) drops DURING the stage → keeps going to the
current run's `R["drops"]`. A boss box **with no** pending (e.g. attached right after a clear) →
current run + WARN in meter.log; a real chest is never dropped. `fail`/`abandoned` write right
away (a boss box only follows a clear).

The pending state is born in `_new_pending` (rec + path + deadline `now + PENDING_CLOSE_GRACE` +
a fresh absorbed list — the constructor is shared with the tests so the shape doesn't drift).
`flush_pending` writes the pending (same atomic write) and runs at **every** window exit point:
deadline expired, checked AFTER the tick's `LOG_LIST` scan (a boss box that surfaces on the SAME
tick as the expiry is still absorbed — effective window `PENDING_CLOSE_GRACE` + ≤1 tick); the
**top of `close_run`** (any status — record order preserved, never two pendings); the
game-closed/re-attach path (the pending is a COMPLETE run — the game closing right after the
clear can't make it vanish); and the `run()` finally. Before writing, `flush_pending` also re-diffs the
record's per-hero plugin damage on ITS stage only (`_refresh_pending_damage`, plugin ≥0.6.0 per-stage
counters): the plugin writes every 250 ms, so a short dungeon's last hits often miss the close snapshot
(live 1.4.3: a 1.2 s sanctuary kept 27%). It only refreshes when the live run is KNOWN to be on another
stage — a same-stage replay, or a run that hasn't adopted its stage yet, could feed its own hits into the
bucket. The close itself already reads the plugin's first snapshot taken AFTER the close (`read_combat_after`,
≤0.6 s) and the next run starts on that same snapshot — one boundary, every hit counted once. ACCEPTED trade-off: a hard kill (AV
SIGKILL) inside the window loses that record. **Live**: live.json's chest count sums the current
run + ABSORBED (`_drop_counts`) — the late boss box RAISES the count with the `stage_key` still
live on the cleared stage (the rising edge the app's cooldown-tracker/drop-notifier detect);
post-flush it drops (baseline in the app, no event). The pending record's full drops do NOT enter
(its grays would hang on the overlay).

## SKIP — `_should_skip_run(measured, clear_time, stage)` (now the converter's SPEC)

A short run **does NOT COUNT** — but **the reader NO LONGER drops it**: it
emits EVERY run to `raw/<id>.json` (skip ≠ vanish; otherwise the user thinks the meter broke and
the app can't mark it as "ignored"). The accounting is applied by the **converter** (app), over
the record's raw fields. `_should_skip_run` stays here as the **canonical drift-tested spec** (the
converter ports it to TS) and is **no longer called** on the emission path. The real rule is:

```
max(measured, clear_time or 0) < 30  AND  stage != 10
```

The `stage != 10` exception keeps the **x-10** (boss-only fight, which can last seconds).
**Careful: `stage` here is the stage NUMBER (`StageNo`), NOT the `EStageType.ACTBOSS`.** These
are DIFFERENT signals: `EStageType` is a stage *type* (value 1) read from another offset; the
predicate compares the number `10` (the `si[1]` derived from the catalog). Don't swap one for the
other — using the type instead of the number here would make normal x-10 runs get dropped.

**Floor in the converter = 15s** (TS constant, non-tunable). The `< 30` here is the reader's
historical value, which the port revisits at **15s**; what the port can NOT lose is the **x-10
exception** (`stage != 10`) — that's the real invariant, not the floor number.

## PARTIAL — `_is_partial(status, clear_time, measured, total_damage)`

**PARTIAL** capture = the meter joined a run **already in progress** (undercounted
damage/gold/xp). It **no longer goes in the record** (`partial` left the raw): the **converter**
derives it from the emitted raw fields (`run_outcome`, `clear_time`, `duration`, `total_damage`) —
same formula — and seals it into `status`. The reader still computes `partial` only to annotate
the summary/console. The real rule (which the converter ports) is:

```
status == "success"  AND  (
    (clear_time >= 30 AND measured < clear_time * PARTIAL_CAPTURE_MIN)   # joined mid-run (<95%)
    OR total_damage <= 0                                                 # success with no damage = lost capture
)
```

`PARTIAL_CAPTURE_MIN` is **0.95** — a clear counts only if the meter captured **≥95%** of it. The
reader (`meter_windows.PARTIAL_CAPTURE_MIN`) and the converter
(`app/src/main/converter/helpers.ts::PARTIAL_CAPTURE_MIN`) **MUST hold the same number**; the
converter is the persisted spec, the reader only annotates `meter.log` / the `[run-close]` diag.

Two points the skill drifted on that the TRUTH (the code + `tests/test_run_lifecycle_predicates.py`)
contradicts:

- the second clause is **`total_damage <= 0`**, NOT `== 0`. Any non-positive damage in a
  success is a lost capture (the game doesn't clear a stage with no damage). This covers the gap
  of x-10s with `clear_time < 30` that skipped the 1st clause and recorded all-zero runs (#163).
- the `clear_time >= 30` gate on the 1st clause is deliberate: x-10 runs (boss, seconds) must
  not be mislabeled as partial — that's why only `<= 0` catches them.

## new_run() initializes ALL the per-run state

`new_run()` is the SOLE source of a run's state and returns the zeroed dict: `dps` (a new
DpsTracker), `mobs`, `start`, the gold baselines (`gold_start`/`gold_live_start`/`gold_save_start`),
`heroes_start`, the live party (`party_live_start`) + the live xp accumulator (`xp_acc`, seeded
with the party at t=0 — see [[invariants/metric-fallback-chains]]), `build`, `drops`,
`party_seen`, `deaths`/`revives`/`killers`, `stage_key` and `adopt_until`. **Golden rule: every
field that ACCUMULATES during the run (gold/xp delta, deaths, drops) has to be born here** —
otherwise the value leaks from the previous run. When adding a new run field, initialize it in
`new_run` AND emit it in `build_raw_record` (see [[invariants/schema-versioning]] and [[guides/add-runs-field]]).

## Related
- [[invariants/instance-selection]] — the run end depends on the LIVE LogManager's LOG_LIST; if the pick grabbed the dead list, `size` never grows and NO run closes.
- [[invariants/schema-versioning]] — new run field: bump `SCHEMA_VERSION` + init in `new_run` + serialize in `close_run`.
- [[invariants/log-event-detection]] — the klass-pointer matching of the `LOG_LIST`'s new entries (what triggers the close).
- [[reference/run-data-map]] — the shape of the record `close_run` emits, field by field.
- [[guides/add-runs-field]] — the end-to-end recipe for adding a field to the run.
