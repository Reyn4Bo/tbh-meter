"""side_content.py — 1.4.0 side content (Shining/Radiant Rift, Resource Sanctuary, Gold Smelter,
Soulstone Altar): which stages they are, and the end-of-run signal they DO give.

Side stages write NO StageClearLog/StageFailedLog, so the log-driven close never fires for them. What
the game writes instead is a reward receipt, `PlayerSaveData.pendingExtraDungeonReward`: NULL while
idle, set the moment a side stage pays out, cleared ~0.5s later (live 1.4.0, all three kinds). That
receipt is the success signal. See docs/invariants/run-lifecycle.md.
"""

from typing import NamedTuple

from config.offsets import PlayerSaveData, ExtraDungeonRewardReceipt

# Stage keys of side content (1.4.0): CRACK 3011xx, DEEPCRACK 3021xx, MATERIALDUNGEON 4011xx,
# GOLDDUNGEON 4021xx, GUILDBOSS 5010xx. Every other stage type sits below 300000 (campaign/act boss/
# event 1101–4901, PLAGUE 2012xx–2014xx). The reader's catalog does not carry the stage TYPE (adding it
# would change the calib shape), so the key range is the rule — guarded against the game data by
# tests/test_side_content.py (fails when a game update puts a type on the wrong side of the line).
SIDE_CONTENT_KEY_MIN = 300_000
SIDE_CONTENT_KEY_MAX = 600_000

# Gold Smelter (GOLDDUNGEON 4021xx — same key-range rule and guard). Its waves are NOT StageInfoData's
# WaveAmount × WaveMonsterAmount (that's 12 × 21 = 252 on 402143, which showed as 190 after the rune
# reduction): each wave is a row of GoldDungeonWaveInfoData, ~5 monsters, no boss, no rune reduction.
# Monsters per wave (waves 1..20) by catalog difficulty (0 NORMAL .. 3 TORMENT), from the 1.4.3 table
# (Difficulty column = this index + 1). Live 1.4.3: 402143 (Torment, 12 waves) → 59 = the kills of both
# full runs. Re-check on a game update (guides/game-update.md, table diff).
GOLD_DUNGEON_KEY_MIN = 402_000
GOLD_DUNGEON_KEY_MAX = 403_000
GOLD_DUNGEON_WAVE_MOBS = {
    0: (5, 5, 5, 5, 5, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    1: (5, 5, 5, 5, 5, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    2: (5, 5, 5, 5, 5, 5, 5, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    3: (5, 5, 5, 5, 5, 5, 5, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
}


def is_gold_dungeon(stage_key):
    """True for a Gold Smelter stage key (GOLD_DUNGEON_KEY_MIN/MAX)."""
    return stage_key is not None and GOLD_DUNGEON_KEY_MIN <= stage_key < GOLD_DUNGEON_KEY_MAX


def gold_dungeon_total_mobs(si):
    """Monsters in a full Gold Smelter run: its first N waves of GOLD_DUNGEON_WAVE_MOBS, N = the catalog
    row's horde / mobs-per-wave (= StageInfoData WaveAmount). None when the row doesn't fit the table."""
    if not si or len(si) < 5 or not si[4]:
        return None
    waves, table = si[2] // si[4], GOLD_DUNGEON_WAVE_MOBS.get(si[3])
    if not table or not 0 < waves <= len(table):
        return None
    return sum(table[:waves])


def is_side_content(stage_key):
    """True for a side-content stage key (see SIDE_CONTENT_KEY_MIN/MAX); False for None/other."""
    return stage_key is not None and SIDE_CONTENT_KEY_MIN <= stage_key < SIDE_CONTENT_KEY_MAX


class RewardReceipt(NamedTuple):
    ptr: int          # the receipt object (identity of one payout)
    stage_key: int
    box_key: int | None
    box_count: int | None
    gold: int         # smelter gold (0 for the other kinds); paid OUTSIDE the combat-gold aggregate


def read_reward_receipt(reader, psd):
    """The pending side-content receipt of the live save, or None (none pending / bad read).

    Only a receipt naming a side-content stage is returned — anything else is a bad read."""
    if not psd:
        return None
    ptr = reader.rptr(psd + PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD)
    if not ptr:
        return None
    sk = reader.ri32(ptr + ExtraDungeonRewardReceipt.STAGE_KEY)
    if not is_side_content(sk):
        return None
    gold = reader.ri64(ptr + ExtraDungeonRewardReceipt.GOLD)
    return RewardReceipt(ptr=ptr, stage_key=sk,
                         box_key=reader.ri32(ptr + ExtraDungeonRewardReceipt.BOX_KEY),
                         box_count=reader.ri32(ptr + ExtraDungeonRewardReceipt.BOX_COUNT),
                         gold=gold if gold is not None and 0 <= gold < 10**15 else 0)


class ReceiptWatcher:
    """Rising edge of the reward receipt: returns each payout ONCE.

    The receipt stays set for several ticks (~0.5s at 10Hz); a payout is "new" when the pointer differs
    from the one seen on the previous tick (None between payouts, so even a reused object fires again).
    `seed()` at attach/re-attach so a receipt already pending is not replayed as a fresh close. Pure."""

    def __init__(self):
        self._last = None

    def seed(self, receipt):
        self._last = receipt.ptr if receipt else None

    def update(self, receipt):
        ptr = receipt.ptr if receipt else None
        fresh = ptr is not None and ptr != self._last
        self._last = ptr
        return receipt if fresh else None
