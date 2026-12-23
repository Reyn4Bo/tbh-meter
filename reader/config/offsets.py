"""
offsets.py — the TBH OFFSET BIBLE, all in one place (single source of truth).

Where it came from: IL2CPP dump (re/dump/dump.cs) of GameAssembly.dll v1.00.07, Unity
6000.0.72f1, TesseractStudio. EVERY value here is VALIDATED live (the meter ran with
them; gold/xp nailed to ±0.1%, stats match the .es3 save).

Reconstructed from docs/run-data-map.md + tools/meter_windows.py + docs/damage-model.md.
There is NO "calibration" (no Cheat Engine): the managers are singletons found at runtime
by an auto-resolver (class-string scan → Il2CppClass → instances; see
il2cpp/resolver). Short-named singletons (ut/yp) via find_class_by_name + nn<T>.

⚠ NEVER confuse the TWO Dictionary entry geometries (see DictFloat vs Dict8B).
⚠ Business-rule constants (curve, filters) do NOT live here — offsets/enums only.
"""

from enum import IntEnum, IntFlag

# --------------------------------------------------------------------------- #
# Process / build
# --------------------------------------------------------------------------- #
PROCESS_NAME = "TaskBarHero.exe"
MODULE_NAME = "GameAssembly.dll"      # all the IL2CPP logic lives here
POINTER_SIZE = 8                      # x64 process
# GAME_VERSION and SCHEMA_VERSION live in meter_windows.py (the SINGLE source for runs.jsonl) — NOT here.
# They used to have dead, stale copies (=5 while the runtime emitted 11); the drift-test
# (test_docs_consistency::test_version_constants_unique) now fails if they reappear.
GOLD_KEY = 100001                     # CurrencySaveData.Key of gold


# --------------------------------------------------------------------------- #
# IL2CPP runtime layout (x64)
# --------------------------------------------------------------------------- #
class Obj:
    KLASS = 0x0                        # every managed object: pointer to Il2CppClass


class String:
    LENGTH = 0x10                      # System.String: int length
    CHARS = 0x14                       # utf-16


class Array:                           # Il2CppArray (T[])
    MAX_LENGTH = 0x18
    DATA = 0x20                        # elements start here (8B/ptr on x64)


class List:                            # System.Collections.Generic.List<T>
    ITEMS = 0x10                       # pointer to the backing array
    SIZE = 0x18


class Dict:                            # Dictionary<K,V>: common fields
    ENTRIES = 0x18                     # _entries (Entry[])
    COUNT = 0x20                       # _count
    DATA = 0x20                        # start of the entries-array data


class DictFloat:
    """Dict entry with a 4-byte VALUE (e.g. Dict<StatType,float> = 64 stats)."""
    STRIDE = 0x10
    HASH = 0x0                         # skip if < 0 (tombstone)
    NEXT = 0x4
    KEY = 0x8                          # int32
    VALUE = 0xC                        # float32


class Dict8B:
    """Dict entry with an 8-byte VALUE — long OR pointer (e.g. the gold Dict<int,long>;
    outer Dict<EAggregateType,Dict>). value@0x10 due to 8-byte alignment.
    *** Do NOT confuse with DictFloat (stride 0x10/val 0xC) — would corrupt gold/stats. ***"""
    STRIDE = 0x18
    HASH = 0x0
    NEXT = 0x4
    KEY = 0x8                          # int32
    VALUE = 0x10                       # int64 OR pointer


class Class:                           # Il2CppClass (il2cpp.h)
    NAME = 0x10                        # const char* (class name)
    ELEMENT_CLASS = 0x40               # == K for a normal class (resolver validation)
    CAST_CLASS = 0x48                  # == K likewise
    PARENT = 0x58                      # superclass (to reach nn<T>)
    STATIC_FIELDS = 0xB8               # static-fields block (sizeof Il2CppClass_1)


class Singleton:
    """nn<a> : MonoBehaviour (TypeDefIndex 2350) — generic singleton base.
    The live instance lives in `static a bbwf` @ STATIC_FIELDS + INSTANCE.
    For Foo:nn<Foo> -> klass(Foo).PARENT (= nn<Foo>) -> STATIC_FIELDS -> INSTANCE."""
    INSTANCE = 0x0                     # bbwf (the singleton)


# ACTk Obscured struct layout (CodeStage.AntiCheat.ObscuredTypes). 32-bit variants (ObscuredInt/Float):
# hash@0x0, hiddenValue@0x4, currentCryptoKey@0x8, fakeValue@0xC. 64-bit ObscuredDouble WIDENS them:
# hash@0x0, hiddenValue@0x8 (long), currentCryptoKey@0x10 (long), fakeValue@0x18 (double). Through 1.00.19
# the PLAIN `fakeValue` decoy was kept in sync with the real value, so reading it was legal; 1.00.20
# KILLED the decoy build-wide (reads 0). The live HeroRuntime level/exp are now RECOVERED by decoding the
# cipher in game/obscured.py (algorithm read from the binary: int = (hidden-key)^key, float =
# f32(key^byteswap_1_2(hidden)), double = f64(key^byteswap8(hidden)) — each cipher is DIFFERENT, and a
# plain hidden^key is GARBAGE, the refuted first guess). The Unit/Monster CORE-STAT ciphers stay
# off-limits (no validated decode + a PLAIN substitute already exists) — see obscured-data-offlimits.
ACTK_FAKE = 0xC                        # fakeValue offset for the 32-bit ObscuredInt/Float (double = 0x18)


# --------------------------------------------------------------------------- #
# Per-class field offsets (dump.cs) — all VALIDATED live
# --------------------------------------------------------------------------- #
class Unit:                            # base of Hero/Monster (dump.cs ~319277)
    HEALTH_CONTROLLER = 0xB0           # -> UnitHealthController
    IS_HERO = 0x100                    # bool b_isHero
    CACHE = 0x3E0                      # Hero.cache -> HeroRuntime (progression wrapper). Unit's LAST field
                                       # `Action OnCrowdControlAppliedAction` grows the base on some
                                       # recompiles: 1.00.14 put it @0x3A0 (Hero.cache 0x3A0->0x3A8), and
                                       # 1.00.27 grew it again @0x3A0->0x3A8 (base +0x8) -> Hero.cache
                                       # 0x3A8->0x3B0. 1.3.2 grew the base +0x28 (OnCrowdControlAppliedAction
                                       # @0x3D0) -> Hero.cache 0x3B0->0x3D8 (type `xs`). 1.4.0 grew it +0x8
                                       # again (@0x3D8) -> Hero.cache 0x3D8->0x3E0 (type `zx`). ⚠ diff_offsets gives a
                                       # FALSE-OK here (the old offset lands on another obfuscated Unit field).
                                       # EVERY Unit subclass field shifts with it (Monster below).
    CORE_STATS_OBSCURED = 0x104        # 12 core stats: ObscuredFloat (XOR) — DO NOT READ (garbage); use
                                       # xd.FINAL_STATS (Dict<StatType,float> PLAIN). Marker for
                                       # docs/invariants/obscured-data-offlimits (test_obscured_markers).


class UnitHealthController:            # HP in PURE float (dump.cs ~319894)
    HP_CURRENT = 0x40                  # VALIDATED (drops when taking damage); damage = Σ drops
    HP_MAX = 0x50                      # 1.3.2: 0x4C->0x50. 0x4C became a read-and-reset accumulator (getters
                                       # hik/fko/isd zero it after reading: reads 0 live). Pinned from the binary:
                                       # init `hbt` does [0x40] = [0x50] (spawn at full HP) and the HP-bar ratio
                                       # is [0x40]/[0x50]; getter `hif` returns [0x50]. Obfuscated class (`pp`):
                                       # diff_offsets can't see it — caught by validate_live [dps] withHpMax=0.


class Monster:                         # extends Unit -> inherits the Unit-base +0x8 growth (see Unit.CACHE)
    STAGE_KEY = 0x424                  # LIVE stageKey (the save's freezes on a stage change).
                                       # 1.00.14: 0x3CC->0x3D4; 1.00.27: 0x3D4->0x3DC (uniform Unit +0x8).
                                       # 1.3.2: 0x3DC->0x410 — NOT a uniform shift (Unit base +0x28 AND the Monster
                                       # body was reordered). Pinned from the binary: the init `hco(EStageType a,
                                       # int stageKey, int monsterKey, ...)` stores a->0x40C, stageKey->0x410,
                                       # monsterKey->0x404, and the getter `int hcj()` returns [this+0x410];
                                       # confirmed live (0x410 == StageCache.INFO.StageKey == the save's key).
                                       # 1.4.0: 0x410->0x424 — Unit base +0x8, plus `bool bsrp` and
                                       # `CrackMonsterGlow m_crackGlow` (rifts) inserted in the Monster body; the
                                       # tail keeps its 1.3.2 shape (EStageType @0x420, stageKey int @0x424).
                                       # ⚠ obfuscated-name field: diff_offsets can only check it by presence.
    CACHE_OBSCURED = 0x3F0             # -> zt.ya (the monster's runtime cache: MonsterInfoData + ObscuredInt/
                                       # Float stats) — DO NOT READ the Obscured values; use the Monster PLAIN
                                       # fields. 1.00.27: 0x3C0; 1.3.2: 0x3E8; 1.4.0: 0x3F0. Marker for
                                       # docs/invariants/obscured-data-offlimits.


class StageManager:                    # singleton (1.4.0 dump: TypeDefIndex 918)
    HERO_LIST = 0x170                  # Hero[] = the live deployed party. 1.3.2: 0x30->0x68 (StageCache/
                                       # string/int/2 longs/bool/dict/2 refs inserted above it). 1.4.0:
                                       # 0x68->0x170 — the rift system (CrackRiftEffect prefabs, CrackJumper
                                       # list, coroutines, …) was inserted at the TOP of the class (+0x108).
                                       # ⚠ diff_offsets gives a FALSE-OK (obfuscated-name class).
    STAGE_KILLS = 0x138                # int `btyg` (1.4.0; was `bgwg` @0x30 in 1.3.2 — the same StageCache/
                                       # string/int triplet, moved +0x108 with the rift block). Monsters killed
                                       # in the CURRENT stage attempt —
                                       # grows +1 per kill and drops to 0 when the stage (re)loads: on a manual
                                       # restart AND on a clear/fail (unlike the deleted DeadMonsterUnit, which
                                       # did not reset on a clear). Replaces DeadMonsterUnit as the reload signal
                                       # (meter_windows.StageReloadDetector debounces the clear case). Live-mapped.


class MonsterSpawnManager:             # singleton (1.3.2 dump: TypeDefIndex 1512)
    MONSTER_LIST = 0x28               # List<Unit> alive
    SUMMONED_LIST = 0x30              # 1.3.2: 0x38->0x30 — the game DELETED `DeadMonsterUnit` (was @0x30,
                                       # the old stage-reload signal) — replaced by StageManager.STAGE_KILLS.


class LogManager:                      # singleton (dump.cs ~339652)
    LOG_LIST = 0x20                    # List<LogData> (run boundary = size grows)
    LOG_BY_TYPE = 0x28                 # Dictionary<ELogType, List<LogData>>


class StageCache:                      # `xo.StageCache` (1.3.2 dump: TypeDefIndex 1037) — the per-stage runtime
                                       # wrapper. Its scalars are ALL Obscured (off-limits); only the readonly
                                       # catalog pointer is PLAIN.
    INFO = 0x10                        # -> StageInfoData (StageKey/Act/StageNo — read via StageInfoData.*)


class StageClearLog:                   # success
    # 1.3.2 replaced the two PLAIN ints `int act @0x40, int stage @0x44` with ONE pointer to the stage's
    # StageCache @0x40 (same 8 bytes, so the fields below did NOT move). act/stage are now read
    # log -> STAGE_CACHE -> StageCache.INFO -> StageInfoData.ACT/STAGE_NO (game/models.log_stage_info).
    STAGE_CACHE = 0x40                 # -> StageCache
    CLEAR_TIME = 0x48                  # int (official seconds)
    IS_BOSS = 0x4C


class StageFailedLog:                  # failure (same 1.3.2 change as StageClearLog)
    STAGE_CACHE = 0x40                 # -> StageCache
    # 1.3.2 SWAPPED the two wave ints (same offsets, crossed meaning). Pinned from the binary: the ctor
    # `.ctor(StageCache, int nowWaveNumber, int totalWaveNumber, bool isActBoss)` stores now->0x4C and
    # total->0x48. Confirmed live: a 3-9 Torment fail read @0x48=30 (total) / @0x4C=25 (reached). Obfuscated
    # field names → diff_offsets cannot see a swap; it showed as `wave 30/25` (now > total) in a live run.
    TOTAL_WAVE = 0x48
    NOW_WAVE = 0x4C
    IS_ACT_BOSS = 0x50


class GetBoxLog:                       # chest drop (ELogType=3). LIVE-CRACKED 2026-06-06.
    BOX_KEY      = 0x40               # System.String* of the TYPE: "TreasureChest_Monster|StageBoss|
                                       # ActBoss" (NOT an item key!). Classify the tier by MONSTER_TYPE.
    MONSTER_KEY  = 0x48               # System.String* "MonsterName_<key>" (the mob that dropped it)
    MONSTER_TYPE = 0x50               # int (EMonsterLogType: Monster=0, Boss=1, ActBoss=2) = chest tier


class HeroDieLog:                      # hero death (ELogType=4). Fields LIVE-CRACKED 2026-06-06:
                                       # the doc (run-data-map.md:145-146) had them SWAPPED. Confirmed
                                       # over 32 live events. Strings in the "Name_<key>" format.
    KILLER_MONSTER = 0x40            # System.String* "MonsterName_<monsterKey>" (who KILLED)
    VICTIM_HERO    = 0x48            # System.String* "HeroName_<heroKey>" (who DIED)


class ResurrectionLog:                 # hero revive (ELogType=5). LIVE-CRACKED: @0x40 = the revived hero
                                       # (5 events confirmed; @0x48/@0x50 empty). Auto-revive ~115s
                                       # if another hero is alive; Priest also has a res skill.
    HERO = 0x40                      # System.String* "HeroName_<heroKey>" (the revived hero)


class CommonSaveData:
    PLAYTIME = 0x20                    # float
    # 1.3.2 inserted firstUnlockHeroKey/maxCompletedStage/lastClearedStageKey above these: +0xC.
    # 1.4.0 inserted ActiveFormationPresetIndex@0x5C (formation presets): +0x4.
    CURRENT_STAGE_KEY = 0x68          # STALE/snapshot (prefer Monster.STAGE_KEY)
    CURRENT_STAGE_WAVE = 0x6C


class PlayerSaveData:                  # plaintext save, snapshot (NOT live)
    # 1.00.12 inserted BoxBucketUseBoxList/BoxBucketGetBoxList (bucket-box feature, IsBucketBox)
    # between settingSaveData and currenySaveDatas → ALL save lists shifted +0x10. Without this,
    # read_gold/read_heroes read the WRONG list → pick_live_psd None → run with heroes=[] → never closed
    # (confirmed live + dump 1.00.12; see the dump offsets).
    # 1.00.19 did it AGAIN (same break class): inserted AlchemyPendingIdList (0x38) + AlchemyReceiptList
    # (0x40) — the alchemy feature — between BoxBucketGetBoxList and currenySaveDatas, so ALL save lists
    # below shifted +0x10 once more.
    # 1.00.23 did it a THIRD time: inserted backendPostList (0x48, List<BackendPostSaveData>) directly
    # above currenySaveDatas → ALL save lists below shifted +0x08.
    # 1.00.27 did it a FOURTH time (+0x08 again): the dump (PlayerSaveData TypeDefIndex 2680) now carries
    # pendingEnchantList@0x48 and backendPostList@0x50 directly ABOVE currenySaveDatas@0x58 (vs
    # backendPostList@0x48 / currenySaveDatas@0x50 in 1.00.23-1.00.25) → ALL save lists below shifted
    # +0x08 once more (CURRENCIES 0x50→0x58 … AGGREGATES 0xB0→0xB8).
    # 1.3.2 did it a FIFTH time: pendingItemRestorationList@0x58 inserted above currenySaveDatas (+0x08 for
    # CURRENCIES…STASH), PLUS relicEquipSaveData@0xC8 between itemSaveDatas and aggregateSaveDatas, and the
    # cube block grew (cubeRecipeSaveDatas@0xB0/cubeSaveLevelData@0xB8) → ITEMS 0xB0→0xC0, AGGREGATES 0xB8→0xD0.
    # 1.4.0 did it a SIXTH time: FormationPresetSaveDatas@0x50, pendingExchange@0x58, pendingExtraDungeonReward
    # @0x60 and goldDungeonProgress@0x68 inserted above backendPostList (+0x20 for CURRENCIES…STASH), plus
    # materialStashSaveDatas@0xC0, stashTabCustomSettings@0xC8, stashTabOrder@0xD0 and remakeTradingStash
    # @0xD8 above the cube block → ITEMS 0xC0→0xF8, AGGREGATES 0xD0→0x108.
    # 1.4.0 side content: the reward a dungeon/rift run just paid out. NULL while nothing is pending;
    # set the instant a side stage finishes (it writes NO StageClearLog) and cleared ~0.5s later — the
    # reader's only end-of-run signal for side content (game/side_content.py, docs/invariants/run-lifecycle).
    PENDING_EXTRA_DUNGEON_REWARD = 0x60  # ExtraDungeonRewardReceipt (pendingExtraDungeonReward)
    CURRENCIES = 0x80                  # List<CurrencySaveData>   (currenySaveDatas)
    HEROES = 0x88                      # List<HeroSaveData>       (heroSaveDatas)
    ATTRIBUTES = 0x98                  # List<AttributeSaveData> (invested skill/passive tree)
    RUNES = 0xA8                       # List<RuneSaveData> — account-wide runes (LIVE-CRACKED 2026-06-09)
    INVENTORY_SLOTS = 0xB0             # List<InventorySaveData> — inventory slot -> item uniqueId
    STASH = 0xB8                       # List<StashSaveData> — stash slot -> item uniqueId (separate from the inv)
    ITEMS = 0xF8                       # List<ItemSaveData> (item data; the slots above reference by uniqueId)
    AGGREGATES = 0x108                 # List<AggregateSaveData> (gold/xp oracle, stale)


class ExtraDungeonRewardReceipt:      # PlayerSaveData.PENDING_EXTRA_DUNGEON_REWARD (1.4.0, plain fields)
    STAGE_KEY = 0x10                   # int: the side stage that paid out (CRACK/DEEPCRACK/…DUNGEON/GUILDBOSS)
    BOX_KEY = 0x30                     # int: reward box itemKey
    BOX_COUNT = 0x34                   # int: boxes paid (sanctuary: damage steps reached; smelter: by waves)
    GOLD = 0x38                        # long: smelter gold — paid straight to the wallet, NOT via combat gold


class RuneSaveData:                    # invested rune node (account-wide). NAME-readable class in the save.
    KEY = 0x10                         # int runeKey (matches data/runes.json -> effect/statType per level)
    LEVEL = 0x14                       # int invested level


class InventorySaveData:               # inventory slot -> item (many empty slots = uniqueId 0)
    UNIQUE_ID = 0x18                   # ulong: points to ItemSaveData.UNIQUE_ID in PlayerSaveData.ITEMS


class StashSaveData:                   # stash slot -> item (same geometry as InventorySaveData)
    UNIQUE_ID = 0x18


class AttributeSaveData:               # invested tree node (run-data-map.md: @0x40, account-wide)
    KEY = 0x10                         # int attributeKey (matches the skill via skill-tree refKey)
    LEVEL = 0x14                       # int invested level = skill/passive level


class CurrencySaveData:
    KEY = 0x10                         # int (GOLD = GOLD_KEY)
    QUANTITY = 0x18                    # long


class AggregateSaveData:               # dump.cs:342642
    TYPE = 0x10                        # int (EAggregateType; GoldEarn=2)
    SUB_KEY = 0x14
    VALUE = 0x18                       # long (cumulative)


class HeroSaveData:
    HERO_KEY = 0x10
    LEVEL = 0x14
    # 1.00.27 restructured HeroSaveData (IsUnLock@0x18 bool inserted + EXP widened): EXP moved 0x1C→0x20
    # AND its type WIDENED float(4B) → DOUBLE(8B) — the dump declares `public double HeroExp; // 0x20`. It
    # MUST be read with reader.rf64 (rf32 grabs only the low 32 mantissa bits = garbage; 0 for round
    # values, which would drop a lvl-1 hero via read_heroes' `lvl>1 or exp>0` gate). The equipped arrays
    # then shift +0x8 (EQUIPPED_ITEMS 0x28→0x30, EQUIPPED_SKILLS 0x30→0x38).
    EXP = 0x20                         # DOUBLE within-level exp (stale save snapshot) — read via reader.rf64
    # 1.3.2 inserted AbilityPoint/AllocatedHeroAbilityPoint (0x28/0x2C — EQUIPPED_ITEMS unchanged) and
    # `bool[] equippedItemBlocked` @0x38 → EQUIPPED_SKILLS 0x38→0x40.
    EQUIPPED_ITEMS = 0x30             # ulong[] of UniqueIds
    EQUIPPED_SKILLS = 0x40           # int[] of SkillKeys


class ItemSaveData:
    ITEM_KEY = 0x10
    UNIQUE_ID = 0x18
    # 1.3.2 inserted PrevUniqueId@0x20, IsChaotic/IsBlocked@0x28 and int[] EnchantCount@0x38: 0x30→0x40.
    ENCHANT_DATA = 0x40              # ItemEnchantSaveData[] (struct, see ItemEnchant)


class ItemEnchant:                     # struct inside ItemSaveData.ENCHANT_DATA
    STRIDE = 0x28                      # 1.3.2: 0x1C→0x28 — `string EnchantVersion` appended @0x20 (8-aligned).
                                       # ⚠ diff_offsets checks the field offsets but NOT the stride.
    TIER = 0x4
    VALUE = 0x8
    RECIPE = 0xC                       # ERecipeType
    STAT_TYPE = 0x18                   # StatType


class ItemInfoData:                    # catalog
    ITEM_KEY = 0x30
    ITEM_TYPE = 0x34
    GRADE = 0x38                       # EGradeType
    PARTS = 0x40                       # EItemParts (slot). 1.3.2: 0x3C→0x40 (EContentType CONTENTTYPE inserted @0x3C)
    LEVEL = 0x6C


class HeroInfoData:                    # catalog
    HERO_KEY = 0x30
    CLASS_TYPE = 0x48                  # EEquipClassType


class StageInfoData:                   # catalog (currentStageKey encodes the mode)
    STAGE_KEY = 0x30
    STAGE_TYPE = 0x40                  # EStageType (x-10 = ACTBOSS, no horde waves)
    DIFFICULTY = 0x44                  # EStageDifficulty (mode)
    ACT = 0x48
    STAGE_NO = 0x4C
    WAVE_AMOUNT = 0x54
    WAVE_MOB_AMOUNT = 0x58


# ----- hero progression runtime (reached via Unit.CACHE) -----
class HeroRuntime:                     # hero progression runtime (1.3.2 dump: class `xs : xz`, TypeDefIndex
                                       # 1064; 1.00.27 was `uy`/2800), reached via Unit.CACHE. 1.4.0 (`zx : bae`,
                                       # TypeDefIndex 1164) inserted `readonly bba` @0x38 right after INFO, so every
                                       # Obscured record below moved +0x8 (level record 0xCC->0xD4, xp 0x110->0x118).
    INFO = 0x30                        # -> HeroInfoData (HeroKey/class) — LIVE party IDENTITY. (bfbm @0x30)
    STATS_HOLDER = 0x10                # -> xd (holder of the 64 stats) — LIVE.
    # LIVE level/exp. 1.00.20 moved them behind the ACTk cipher (the PLAIN `fakeValue` decoy was
    # zeroed build-wide). RECOVERED read-only by decoding the cipher IN PLACE — the algorithm was read
    # from the binary (disasm of op_Implicit in GameAssembly.dll) and reimplemented in game/obscured.py:
    #   ObscuredInt    level (record `bfcf` @0xCC)  = (hidden - key) ^ key           (hidden@+0x4, key@+0x8)
    #   ObscuredDouble xp    (record `bfcj` @0x110) = float64(key ^ byteswap8(hidden)) (hidden@+0x8, key@+0x10)
    # 1.00.27 WIDENED the within-level xp field ObscuredFloat -> ObscuredDouble (was record @0x10C, a 4-byte
    # ObscuredFloat with hidden@+0x4/key@+0x8/fake@+0xC): the xp hidden/key are now 8-byte `long`s read via
    # ru64 (rf32/ru32 would grab only the low 32 bits = garbage) and decoded by decode_obscured_double. Same
    # float->double widening as HeroSaveData.HeroExp. LEVEL is UNCHANGED (still ObscuredInt @0xCC). The key is
    # read live each tick (handles ACTk key-rotation). Gated by the validate_live oracle (decoded == save
    # level/xp) — see obscured-data-offlimits. Confirmed live (1.00.20): level 91/94/101 == save.
    LEVEL_HIDDEN = 0xD8                # ObscuredInt level (record 0xD4): hiddenValue   @ +0x4  (int32)
    LEVEL_KEY = 0xDC                   #                                  currentCryptoKey @ +0x8  (int32)
    EXP_HIDDEN = 0x120                 # ObscuredDouble xp (record 0x118): hiddenValue   @ +0x8  (long, ru64)
    EXP_KEY = 0x128                    #                                   currentCryptoKey @ +0x10 (long, ru64)
    LEVEL_FAKE = 0xE0                  # ObscuredInt level fakeValue @ +0xC (DEAD: reads 0 since 1.00.20)
    EXP_FAKE = 0x130                   # ObscuredDouble xp fakeValue @ +0x18 (double, DEAD) for _raw_hero_list


# ----- Plaguelands pollution (game 1.3.2) -----
# Path (all read-only): class `Plaguelands` -> Class.STATIC_FIELDS -> CONTROLLER -> PlaguelandsController
# -> STATE -> PollutionState. The two classes resolve by their STABLE names (metrics/pollution.py), the
# state's own name (`wh`) drifts per build and is never used. Read by metrics/pollution.py.
class Plaguelands:                     # static class `xo.Plaguelands` (1.3.2 dump TypeDefIndex 999)
    CONTROLLER = 0x10                  # static `birr` -> PlaguelandsController (the live instance)


class PlaguelandsController:           # `xo.PlaguelandsController` (1.3.2 dump TypeDefIndex 1001)
    STATE = 0x20                       # `biry` -> PollutionState (`xo.wh`)


class PollutionState:                  # `xo.wh` (1.3.2 dump TypeDefIndex 1002) — every field is ACTk Obscured.
    # No PLAIN substitute exists client-side (the plain pollutionValue only rides transient server *Result
    # objects), so it is DECODED in place like HeroRuntime level/xp (see obscured-data-offlimits). Field
    # meaning verified LIVE 2026-11-24 against the in-game gauge "28/500": the value ticked 27 -> 28 exactly
    # one charge period (360 s) after its update time. The other ObscuredInts (`bism`/`biss`/`bist` =
    # 2110/3110/4110 unlock stage keys, `bisp`=100, `bisq`=60, `bisr`=30) are NOT read: unverified meaning.
    VALUE_HIDDEN = 0x18                # ObscuredLong `bisk` (record 0x10): hiddenValue      @ +0x8  (long, ru64)
    VALUE_KEY = 0x20                   #                                     currentCryptoKey @ +0x10 (long, ru64)
    MAX_HIDDEN = 0x64                  # ObscuredInt `bisn` (record 0x60) = pollution max (500): hidden @ +0x4
    MAX_KEY = 0x68                     #                                                         key    @ +0x8
    CHARGE_SEC_HIDDEN = 0x74           # ObscuredInt `biso` (record 0x70) = seconds per +1 (360): hidden @ +0x4
    CHARGE_SEC_KEY = 0x78              #                                                          key    @ +0x8


class StatsHolder:                     # `xd` (dump.cs:342026)
    MODIFIER_MGR = 0x10                # betr -> uq (raw list of modifiers)
    FINAL_STATS = 0x18                # bets -> Dict<StatType,float> (64 FINAL stats; DictFloat)
    SECOND = 0x20                      # bett -> 2nd cache


class AggregateManager:                # LIVE GOLD. dump.cs:336558 named it `ut`; the obfuscated name
                                       # DRIFTS per build (nailed: became `uu`, and `ut` is now a different
                                       # class) -> do NOT resolve by name. metrics/gold.py finds it by
                                       # STRUCTURE (name-free); this OFFSET is stable. See docs/value-mapping-plan.md.
    AGGREGATES = 0x20                  # beid -> Dict<EAggregateType, Dict<SubKey,long>> (Dict8B)
    # GoldEarn[SubKey 1] = COMBAT gold (cumulative). Do NOT sum the SubKeys: SubKey 0 is the
    # TOTAL (rollup = 1+2+3) and 2/3 are noise (sale/idle/quest). Logic in metrics/gold.py.


# ----- stat-modifier system (docs/damage-model.md) -----
class StatModifier:                    # `up` (dump.cs:336258)
    STAT_TYPE = 0x10
    MOD_TYPE = 0x14                    # MODTYPE (FLAT/ADDITIVE/MULTIPLICATIVE)
    VALUE = 0x18                       # float
    MOD_SOURCE = 0x1C                  # MODSOURCE
    # fold (gbm @RVA 0x936E20): stat = (base+Σflat) × (1+Σadditive) × Π(multiplicative)


class DamageInfo:                      # struct (dump.cs:319209) — per-hit damage (transient)
    ATTACKER = 0x0
    ORIGIN_DAMAGE = 0x8
    IS_CRITICAL = 0xC
    DAMAGE_ATTRIBUTE = 0x10            # EDamageAttribute
    # 1.4.0 DELETED `EDamageType DamageType` (was @0x14; the enum itself still exists) and packed the
    # bools: HitEffects 0x20->0x18. Not read by the reader (transient struct) — kept for the tripwire.
    HIT_EFFECTS = 0x18


# --------------------------------------------------------------------------- #
# Enums (verbatim from dump.cs)
# --------------------------------------------------------------------------- #
class StatType(IntEnum):
    NONE = 0; AttackDamage = 1; AttackSpeed = 2; CriticalChance = 3; CriticalDamage = 4
    MaxHp = 5; Armor = 6; MovementSpeed = 7; AreaOfEffect = 8; BaseAttackCountReduction = 9
    CooldownReduction = 10; SkillRangeExpansion = 11; FireResistance = 12; ColdResistance = 13
    LightningResistance = 14; ChaosResistance = 15; DodgeChance = 16; BlockChance = 17
    MaxDodgeChance = 18; MaxBlockChance = 19; Multistrike = 20; HpLeech = 21; ProjectileCount = 22
    HpRegenPerSec = 23; PhysicalDamagePercent = 24; FireDamagePercent = 25; ColdDamagePercent = 26
    LightningDamagePercent = 27; ChaosDamagePercent = 28; MaxFireResistance = 29
    MaxColdResistance = 30; MaxLightningResistance = 31; MaxChaosResistance = 32; AddHpPerHit = 33
    DamageReduction = 34; PhysicalDamageReduction = 35; FireDamageReduction = 36
    ColdDamageReduction = 37; LightningDamageReduction = 38; ChaosDamageReduction = 39
    DamageAbsorption = 40; DamageAddition = 41; PhysicalDamageAddition = 42; FireDamageAddition = 43
    ColdDamageAddition = 44; LightningDamageAddition = 45; ChaosDamageAddition = 46
    IncreaseExpAmount = 47; AdditionalExp = 48; CastSpeed = 49; SkillHealIncrease = 50
    SkillDurationIncrease = 51; AllElementalResistance = 52; IncreaseProjectileDamage = 53
    IncreaseMeleeDamage = 54; IncreaseAreaOfEffectDamage = 55; IncreaseSummonDamage = 56
    IncreaseProjectileSpeed = 57; AddHpPerKill = 58; AddAllSkillLevel = 59
    ElementalBlockChance = 60; ElementalDodgeChance = 61; MaxElementalBlockChance = 62
    MaxElementalDodgeChance = 63
    # 64-83 verbatim from the 1.4.0 dump (64-81 arrived over the 1.3.x builds, 82/83 in 1.4.0). Only names
    # for the run record's item-mod labels (build.py); the 64-slot FINAL_STATS read is unaffected.
    MaxAllElementalResistance = 64; FullHpTargetCriticalChance = 65; AttackAndCastSpeed = 66
    BossDamage = 67; FullHpTargetDamage = 68; LowHpTargetDamage = 69; DecreaseFireResistance = 70
    WaveStartMovementSpeed = 71; DecreaseColdResistance = 72; CrowdControlDurationReduction = 73
    GoldAmount = 74; OnHitDamageReduction = 75; LowHpDamageReduction = 76
    DecreaseLightningResistance = 77; ReviveCooldownReduction = 78; OnReviveAttackDamage = 79
    DecreaseChaosResistance = 80; DecreaseAttackDamage = 81; SkillDamage = 82; BossDamageReduction = 83


class EAggregateType(IntEnum):
    MonsterKill = 0; HeroDeath = 1; GoldEarn = 2; BoxObtain = 3; ItemObtain = 4; Synthesis = 5
    Alchemy = 6; Crafting = 7; Offering = 8; Extraction = 9; Decoration = 10; Engraving = 11
    Inscription = 12; StageClear = 13; StageFail = 14; PlayTime = 15; BoxOpen = 16


class ELogType(IntEnum):
    NONE = 0; StageClear = 1; GetItemWithBoxOpen = 2; GetBox = 3; HeroDie = 4; HeroResurrection = 5
    HeroLevelUp = 6; StageFailed = 7; SynthesisResult = 8; AlchemyResult = 9; DecorationResult = 10
    EngravingResult = 11; InscriptionResult = 12; OfferingResult = 13; CraftingResult = 14
    ExtractionResult = 15


class EMonsterLogType(IntEnum):         # dump.cs — who dropped the chest (GetBoxLog.beox @0x50)
    Monster = 0; Boss = 1; ActBoss = 2


class EDamageAttribute(IntEnum):       # dump.cs:355638
    Physical = 0; Fire = 1; Cold = 2; Lightning = 3; Chaos = 4; AllElement = 5; NONE = 6


class EDamageType(IntFlag):            # dump.cs:355651 ([Flags])
    NONE = 0; Melee = 1; Projectile = 2; AOE = 4; Summon = 8; DOT = 16; Trap = 32


class EEquipClassType(IntEnum):        # dump.cs:354930
    All = 0; Knight = 1; Ranger = 2; Sorcerer = 3; Priest = 4; Hunter = 5; Slayer = 6


class EGradeType(IntEnum):
    COMMON = 0; UNCOMMON = 1; RARE = 2; LEGENDARY = 3; IMMORTAL = 4; ARCANA = 5; BEYOND = 6
    CELESTIAL = 7; DIVINE = 8; COSMIC = 9; NONE = 10


class EItemParts(IntEnum):
    NONE = 0; MAIN_WEAPON = 1; SUB_WEAPON = 2; HELMET = 3; ARMOR = 4; GLOVES = 5; BOOTS = 6
    AMULET = 7; EARING = 8; RING = 9; BRACER = 10


class ERecipeType(IntEnum):
    ALCHEMY = 0; SYNTHESIS = 1; CRAFTING = 2; DECORATION = 3; ENGRAVING = 4; INSCRIPTION = 5
    OFFERING = 6; EXTRACTION = 7; NONE = 8


class EStageDifficulty(IntEnum):       # currentStageKey: 1xxx/2xxx/3xxx/4xxx
    Normal = 0; Nightmare = 1; Hell = 2; Torment = 3


class EStageType(IntEnum):             # StageInfoData.STAGE_TYPE (run-data-map.md:119)
    NORMAL = 0; ACTBOSS = 1; PLAGUE = 2; CONTAMINACTBOSS = 3; EVENT = 4   # 2..4 new in 1.3.2
    CRACK = 5; MATERIALDUNGEON = 6; GOLDDUNGEON = 7; DEEPCRACK = 8; GUILDBOSS = 9   # 5..9 new in 1.4.0


class MODTYPE(IntEnum):                # dump.cs:336237 — how the modifier enters the fold
    FLAT = 0; ADDITIVE = 1; MULTIPLICATIVE = 2


class MODSOURCE(IntEnum):              # dump.cs:336246
    BASE = 0; ITEM = 1; ATTRIBUTE = 2; PASSIVE = 3; AccountStatus = 4; StatusEffect = 5
    BuffSkill = 6; ENVIRONMENT = 7


def name_map(enum_cls):
    """{value: name} of an IntEnum — for exporting catalogs to the front (--dump-catalogs)."""
    return {m.value: m.name for m in enum_cls}
