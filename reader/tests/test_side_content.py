"""Tests for game/side_content.py — 1.4.0 side content (rifts / sanctuary / smelter / altar).

Side stages write no StageClearLog; the run ends on the save's reward receipt. Covered:
  - the key-range rule agrees with every stage TYPE in the committed game data (drift tripwire)
  - read_reward_receipt: null / non-side / plausible receipt / implausible gold
  - ReceiptWatcher: one fire per payout, seed skips an already-pending receipt, reused object refires
  - save.save_stage_key refuses a side key (the save keeps it after returning to the campaign)
"""

import json
import os

import pytest

from config.offsets import CommonSaveData, ExtraDungeonRewardReceipt, PlayerSaveData
from game import save
from game.side_content import (GOLD_DUNGEON_WAVE_MOBS, ReceiptWatcher, RewardReceipt, gold_dungeon_total_mobs,
                               is_gold_dungeon, is_side_content, read_reward_receipt)
from metrics.progress import stage_total_mobs
from tests.conftest import MockReader

_STAGES = os.path.join(os.path.dirname(__file__), "..", "..", "data", "json", "stages.json")
_SIDE_TYPES = {"CRACK", "DEEPCRACK", "MATERIALDUNGEON", "GOLDDUNGEON", "GUILDBOSS"}

PSD, REC = 0x1000, 0x5000


def _receipt_mem(stage_key=402143, gold=548_415_000, box_key=961134, box_count=3):
    return {PSD + PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD: REC,
            REC + ExtraDungeonRewardReceipt.STAGE_KEY: stage_key,
            REC + ExtraDungeonRewardReceipt.BOX_KEY: box_key,
            REC + ExtraDungeonRewardReceipt.BOX_COUNT: box_count,
            REC + ExtraDungeonRewardReceipt.GOLD: gold}


class TestKeyRange:
    @pytest.mark.skipif(not os.path.isfile(_STAGES), reason="data/json/stages.json not in this checkout")
    def test_range_matches_every_stage_type_in_game_data(self):
        # If a game update adds a stage type on the wrong side of the line, this fails: fix the range
        # (or carry the stage type in the catalog) before the reader opens phantom side runs.
        with open(_STAGES, encoding="utf-8") as f:
            stages = json.load(f)
        wrong = [(s["key"], s["type"]) for s in stages
                 if is_side_content(s["key"]) != (s["type"] in _SIDE_TYPES)]
        assert wrong == []
        assert any(s["type"] in _SIDE_TYPES for s in stages)

    def test_none_and_campaign_are_not_side(self):
        assert not is_side_content(None)
        assert not is_side_content(4309)        # 3-9 Torment
        assert not is_side_content(201420)      # plaguelands

    @pytest.mark.skipif(not os.path.isfile(_STAGES), reason="data/json/stages.json not in this checkout")
    def test_gold_dungeon_range_matches_game_data(self):
        with open(_STAGES, encoding="utf-8") as f:
            stages = json.load(f)
        assert [(s["key"], s["type"]) for s in stages
                if is_gold_dungeon(s["key"]) != (s["type"] == "GOLDDUNGEON")] == []

    def test_side_keys(self):
        for k in (301190, 302140, 401143, 402111, 501003):
            assert is_side_content(k)


class TestReadRewardReceipt:
    def test_no_psd_or_null_receipt(self):
        assert read_reward_receipt(MockReader(), None) is None
        assert read_reward_receipt(MockReader({PSD + PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD: 0}), PSD) is None

    def test_smelter_receipt(self):
        r = read_reward_receipt(MockReader(_receipt_mem()), PSD)
        assert r == RewardReceipt(ptr=REC, stage_key=402143, box_key=961134, box_count=3, gold=548_415_000)

    def test_non_side_stage_is_a_bad_read(self):
        assert read_reward_receipt(MockReader(_receipt_mem(stage_key=4309)), PSD) is None

    def test_implausible_gold_reads_as_zero(self):
        assert read_reward_receipt(MockReader(_receipt_mem(gold=None)), PSD).gold == 0
        assert read_reward_receipt(MockReader(_receipt_mem(gold=-5)), PSD).gold == 0


def _r(ptr, sk=301190):
    return RewardReceipt(ptr=ptr, stage_key=sk, box_key=950901, box_count=1, gold=0)


class TestReceiptWatcher:
    def test_fires_once_per_payout(self):
        w = ReceiptWatcher()
        assert w.update(None) is None
        assert w.update(_r(REC)) == _r(REC)
        assert w.update(_r(REC)) is None        # still pending on the next ticks
        assert w.update(_r(REC)) is None
        assert w.update(None) is None           # cleared

    def test_reused_object_fires_again_after_clearing(self):
        w = ReceiptWatcher()
        w.update(_r(REC))
        w.update(None)
        assert w.update(_r(REC)) == _r(REC)

    def test_seed_skips_a_receipt_pending_at_attach(self):
        w = ReceiptWatcher()
        w.seed(_r(REC))
        assert w.update(_r(REC)) is None
        assert w.update(_r(REC + 0x100)) == _r(REC + 0x100)


class TestSaveStageKey:
    CSD = 0x2000

    def _key(self, value):
        return save.save_stage_key(MockReader({self.CSD + CommonSaveData.CURRENT_STAGE_KEY: value}), self.CSD)

    def test_campaign_key_passes(self):
        assert self._key(4309) == 4309

    def test_side_key_is_refused(self):
        assert self._key(401143) is None

    def test_no_csd(self):
        assert save.save_stage_key(MockReader(), None) is None


class TestGoldDungeonTotal:
    """The Gold Smelter's waves come from GoldDungeonWaveInfoData (~5 mobs each, no boss, no rune reduction) —
    StageInfoData's 12 × 21 made 402143 show 190 (after a 3-wave rune reduction) instead of 59."""

    ROW_402143 = [3, 14, 252, 3, 21]    # seed catalog row: act, stage, horde (12 × 21), Torment, mobs/wave

    def test_torment_12_waves_is_the_59_kills_seen_live(self):
        assert gold_dungeon_total_mobs(self.ROW_402143) == 59
        assert stage_total_mobs(self.ROW_402143, reduction=3, stage_key=402143) == 59

    def test_every_smelter_row(self):
        # (horde, diff, mobs/wave) of all 12 smelter stages in the 1.4.3 seed → waves 3/6/9, 3/6/9, 4/8/12, 4/8/12
        rows = {402111: (33, 0, 11), 402113: (99, 0, 11), 402121: (45, 1, 15), 402131: (72, 2, 18),
                402133: (216, 2, 18), 402141: (84, 3, 21)}
        got = {k: gold_dungeon_total_mobs([3, 14, h, d, w]) for k, (h, d, w) in rows.items()}
        assert got == {402111: 15, 402113: 44, 402121: 15, 402131: 20, 402133: 59, 402141: 20}

    def test_unusable_rows(self):
        assert gold_dungeon_total_mobs(None) is None
        assert gold_dungeon_total_mobs([3, 14, 0, 3, 0]) is None             # no waves
        assert gold_dungeon_total_mobs([3, 14, 21 * 30, 3, 21]) is None      # more waves than the table
        assert gold_dungeon_total_mobs([3, 14, 252, 9, 21]) is None          # unknown difficulty

    def test_every_difficulty_has_20_waves(self):
        assert sorted(GOLD_DUNGEON_WAVE_MOBS) == [0, 1, 2, 3]
        assert all(len(t) == 20 for t in GOLD_DUNGEON_WAVE_MOBS.values())

    def test_campaign_total_unchanged(self):
        assert stage_total_mobs([3, 9, 651, 3, 21], reduction=3, stage_key=4309) == 589
        assert stage_total_mobs([3, 9, 651, 3, 21], reduction=3) == 589
