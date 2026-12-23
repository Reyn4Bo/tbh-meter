// tbh-meter combat plugin — per-hero damage attribution from INSIDE the game (BepInEx 6, IL2CPP).
//
// WHY a plugin: the read-only reader can measure TEAM damage (Σ monster HP drops) but not WHO dealt it —
// the attacker lives only in the transient DamageInfo passed to the damage call (game 1.3.2 experiment:
// read-only attribution failed, held-out R² < 0). This plugin OBSERVES that call; it never changes a value.
//
// HOW (game 1.4.0): a native detour on the static damage pipeline entry `qw.itn(ref DamageInfo)` — every hit,
// on a monster OR a hero, is resolved there (1.3.2's per-unit `Monster.hal`/`Hero.hal` no longer exist). x64
// IL2CPP ABI (verified by disassembly, 1.4.0): rcx = DamageInfo* (ref), rdx = MethodInfo*. The pipeline rolls
// crit/attribute, then applies HP through `Unit.imb(in DamageInfo)` on DamageInfo.Target; extra hits and
// redistribution re-enter `itn`. Per call we read the TARGET's HP before/after the ORIGINAL call → the REAL
// damage (overkill excluded, the same measure as the reader's team damage): a Monster target credits the
// attacker (damage dealt), a Hero target credits the victim (damage taken). The original is ALWAYS called and
// the body never throws into the game.
//
// VALIDATED live (1.3.2, Monster.hal): plugin total matched the reader's team damage at ratio 1.000, summon hits
// arrive with the summoning HERO as the attacker. 1.4.0: re-validate the same ratio after a port.
//
// OUTPUT: every WRITE_MS (250 ms since 0.5.1), %USERPROFILE%\tbh-meter-mod\combat.json — CUMULATIVE counters since the plugin
// loaded (per hero + per non-hero attacker class + total, and since 0.6.0 per target stage), stamped with the game `pid` so a consumer can
// reject a stale file from an earlier session. Consumers diff two snapshots for a window (the reader does,
// per run). Atomic write (tmp + rename).
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading;
using BepInEx;
using BepInEx.Logging;
using BepInEx.Unity.IL2CPP;
using BepInEx.Unity.IL2CPP.Hook;
using Il2CppInterop.Runtime;

namespace TbhMeterCombat;

/// <summary>Raw field offsets (game 1.4.0 dump). Mirrors reader/config/offsets.py — re-check on a game update.</summary>
internal static class Off
{
    public const int UnitHealthController = 0xB0; // Unit.UnitHealthController (qa)
    public const int HpCurrent = 0x40;            // qa: current HP (float)
    public const int HeroCache = 0x3E0;           // Hero.cache -> zx (HeroRuntime); 0x3D8 until 1.3.2
    public const int RuntimeInfo = 0x30;          // zx -> HeroInfoData
    public const int HeroKey = 0x30;              // HeroInfoData.HeroKey (int)
    // DamageInfo (struct, offsets inside the struct)
    public const int DiAttacker = 0x00;           // Unit
    public const int DiOriginDamage = 0x08;       // float
    public const int DiIsCritical = 0x0C;         // bool (rolled INSIDE itn — read after the call)
    public const int DiAttribute = 0x10;          // EDamageAttribute (int; AttributeOverride already folded in by itn)
    public const int DiIsRedistributed = 0x20;    // bool
    public const int DiSource = 0x24;             // EDamageSource (int)
    public const int DiTarget = 0x28;             // cfj (IDamageable) — the Unit object
    public const int DiSkillCache = 0x40;         // bac (skill runtime); null for status DOT / reflect
    // 1.4.0 dropped DamageInfo.DamageType / IsBaseAttackDamage: both now come from the skill (the struct's own
    // getters do exactly this — disassembled 1.4.0).
    public const int SkillInfo = 0x10;            // bac -> SkillInfoData
    public const int SkillActivationType = 0x48;  // SkillInfoData.ActivationType (0 = BASEATTACK)
    public const int SkillDeliveryType = 0x54;    // SkillInfoData.DamageDeliveryType (EDamageType flags)
    public const int MonsterStageKey = 0x424;     // Monster: the stage the monster belongs to (int; reader's
                                                  // Monster.STAGE_KEY — same offset through 1.4.3)
}

internal sealed class Acc
{
    public double Damage, CritDamage, BaseAttackDamage, RedistributedDamage, OriginDamage;
    public long Hits, Crits;
    public readonly Dictionary<int, double> ByType = new(), ByAttribute = new(), BySource = new();

    public double MaxHit;

    public void Add(double dmg, float origin, bool crit, bool baseAtk, bool redistributed, int type, int attr, int src)
    {
        Damage += dmg; OriginDamage += origin; Hits++;
        if (dmg > MaxHit) MaxHit = dmg;
        if (crit) { Crits++; CritDamage += dmg; }
        if (baseAtk) BaseAttackDamage += dmg;
        if (redistributed) RedistributedDamage += dmg;
        ByType[type] = (ByType.TryGetValue(type, out var a) ? a : 0) + dmg;
        ByAttribute[attr] = (ByAttribute.TryGetValue(attr, out var b) ? b : 0) + dmg;
        BySource[src] = (BySource.TryGetValue(src, out var c) ? c : 0) + dmg;
    }

    public object Snapshot() => new
    {
        damage = Damage, hits = Hits, crits = Crits, crit_damage = CritDamage, base_attack_damage = BaseAttackDamage,
        redistributed_damage = RedistributedDamage, origin_damage = OriginDamage, max_hit = MaxHit,
        by_type = Keyed(ByType), by_attribute = Keyed(ByAttribute), by_source = Keyed(BySource),
    };

    private static Dictionary<string, double> Keyed(Dictionary<int, double> d)
    {
        var o = new Dictionary<string, double>(d.Count);
        foreach (var kv in d) o[kv.Key.ToString()] = kv.Value;
        return o;
    }
}

[BepInPlugin(Guid, "tbh-meter combat", Version)]
public sealed class Plugin : BasePlugin
{
    public const string Guid = "wiki.tbh.meter.combat";
    // 0.4: + damage TAKEN per hero, max_hit; 0.4.1: nested hits not double-counted;
    // 0.5.0: game 1.4.0 — one hook on the static pipeline qw.itn (dealt + taken), type/base-attack from the skill
    // 0.5.1: write every 250 ms (was 1 s) — a run's per-hero damage is the diff of two snapshots, and with a 1 s
    // cadence the last <1 s of a run landed in the NEXT run (live 1.4.0: a 1.2 s Resource Sanctuary run kept
    // 36K of its 29.5M; the rest went to the following farm run).
    // 0.6.0: dealt damage is ALSO bucketed by the target monster's stage (`stages` in combat.json, additive —
    // FormatVersion stays 1). A consumer can then diff ONE stage's counters, so the last hits of a 1 s dungeon run
    // that miss the snapshot at its close are recovered later instead of landing in the next (other-stage) run.
    public const string Version = "0.6.0";
    /// <summary>combat.json format version (bump on a breaking shape change; the reader checks it).</summary>
    public const int FormatVersion = 1;
    private const string GameNamespace = "TaskbarHero";
    // Obfuscated names (1.4.0) — they drift on a game recompile; the plugin then logs and stays idle.
    private const string PipelineClass = "qw";   // global namespace, static class of DamageInfo methods
    private const string PipelineEntry = "itn";  // public static void itn(ref DamageInfo a)

    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate void ItnFn(IntPtr damageInfo, IntPtr method);

    private static ManualLogSource _log;
    private static ItnFn _original;
    private static ItnFn _hook;            // kept alive: the native side holds a pointer to it
    private static INativeDetour _detour;
    private static IntPtr _heroKlass, _monsterKlass;
    private static readonly object Gate = new();
    private static readonly Dictionary<int, Acc> Heroes = new();
    private static readonly Dictionary<string, Acc> Others = new();
    private static readonly Dictionary<int, Acc> Taken = new();   // damage TAKEN per victim hero
    private static readonly Dictionary<int, StageAcc> Stages = new(); // dealt, per target stage key (0.6.0)
    private static readonly Dictionary<IntPtr, string> KlassName = new();
    private static readonly Acc Total = new();
    private static long _errors;
    private static Timer _writer;
    private const int WRITE_MS = 250;
    private static int _writing;   // 1 while a Write() runs — a slow write must not overlap the next tick
    private static string _outPath;
    private static readonly long StartMs = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
    private static readonly int Pid = Environment.ProcessId;

    public override void Load()
    {
        _log = Log;
        try
        {
            // Hero/Monster live in namespace "TaskbarHero"; the pipeline class in the global namespace.
            _monsterKlass = FindClass(GameNamespace, "Monster");
            _heroKlass = FindClass(GameNamespace, "Hero");
            IntPtr method = ResolveEntry();
            if (method == IntPtr.Zero || _heroKlass == IntPtr.Zero || _monsterKlass == IntPtr.Zero)
            {
                _log.LogError($"class/method not found (Monster={_monsterKlass}, Hero={_heroKlass}, {PipelineClass}.{PipelineEntry}={method}) — game updated? plugin idle.");
                return;
            }
            IntPtr fn = Marshal.ReadIntPtr(method); // MethodInfo->methodPointer (first field)
            IntPtr ga = GetModuleHandle("GameAssembly.dll");
            _log.LogInfo($"{PipelineClass}.{PipelineEntry} at GameAssembly+0x{(fn.ToInt64() - ga.ToInt64()):X}");
            _hook = Itn;
            _detour = INativeDetour.CreateAndApply(fn, _hook, out _original);

            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "tbh-meter-mod");
            Directory.CreateDirectory(dir);
            _outPath = Path.Combine(dir, "combat.json");
            _writer = new Timer(_ => Write(), null, WRITE_MS, WRITE_MS);
            _log.LogInfo($"hooked; writing {_outPath} every {WRITE_MS} ms");
        }
        catch (Exception e)
        {
            _log.LogError($"load failed — plugin idle: {e}");
        }
    }

    /// <summary>The pipeline entry, only if its SHAPE still matches: static, one parameter of type
    /// `DamageInfo&amp;`. A same-named method of another shape after a recompile must not be detoured with
    /// this signature (wrong ABI = crash), so anything else → zero (plugin idle).</summary>
    private static IntPtr ResolveEntry()
    {
        IntPtr klass = FindClass("", PipelineClass);
        if (klass == IntPtr.Zero) return IntPtr.Zero;
        IntPtr method = IL2CPP.il2cpp_class_get_method_from_name(klass, PipelineEntry, 1);
        if (method == IntPtr.Zero) return IntPtr.Zero;
        string param = Marshal.PtrToStringAnsi(IL2CPP.il2cpp_type_get_name(IL2CPP.il2cpp_method_get_param(method, 0))) ?? "";
        if (IL2CPP.il2cpp_method_is_instance(method) || !param.EndsWith("DamageInfo&", StringComparison.Ordinal))
        {
            _log.LogError($"{PipelineClass}.{PipelineEntry} has an unexpected shape (instance={IL2CPP.il2cpp_method_is_instance(method)}, param='{param}')");
            return IntPtr.Zero;
        }
        return method;
    }

    [DllImport("kernel32", CharSet = CharSet.Unicode)]
    private static extern IntPtr GetModuleHandle(string name);

    /// <summary>Class by namespace + name, searched across every loaded IL2CPP image via the raw il2cpp_* API
    /// (independent of interop naming). Zero + a log of the image names when absent.</summary>
    private static unsafe IntPtr FindClass(string ns, string name)
    {
        IntPtr domain = IL2CPP.il2cpp_domain_get();
        uint count = 0;
        IntPtr* assemblies = IL2CPP.il2cpp_domain_get_assemblies(domain, ref count);
        var images = new List<string>();
        for (int i = 0; i < count; i++)
        {
            IntPtr image = IL2CPP.il2cpp_assembly_get_image(assemblies[i]);
            IntPtr klass = IL2CPP.il2cpp_class_from_name(image, ns, name);
            if (klass != IntPtr.Zero) return klass;
            images.Add(Marshal.PtrToStringAnsi(IL2CPP.il2cpp_image_get_name(image)));
        }
        _log.LogWarning($"class {ns}.{name} not in {count} images: {string.Join(", ", images)}");
        return IntPtr.Zero;
    }

    /// <summary>Dealt damage on ONE stage's monsters: the total + per hero.</summary>
    private sealed class StageAcc
    {
        public readonly Acc Total = new();
        public readonly Dictionary<int, Acc> Heroes = new();
    }

    /// <summary>One itn call on the stack: the unit it hits + the HP that NESTED itn calls on the SAME unit
    /// removed while it ran.</summary>
    private sealed class HitFrame { public IntPtr Target; public double Nested; }
    [ThreadStatic] private static List<HitFrame> _stack;

    private static unsafe void Itn(IntPtr di, IntPtr method)
    {
        float before = -1f;
        IntPtr target = IntPtr.Zero, hc = IntPtr.Zero, klass = IntPtr.Zero;
        try
        {
            if (di != IntPtr.Zero) target = *(IntPtr*)(di + Off.DiTarget);
            if (target != IntPtr.Zero)
            {
                klass = IL2CPP.il2cpp_object_get_class(target);
                if (klass == _monsterKlass || klass == _heroKlass)
                {
                    hc = *(IntPtr*)(target + Off.UnitHealthController);
                    if (hc != IntPtr.Zero) before = *(float*)(hc + Off.HpCurrent);
                }
            }
        }
        catch { Interlocked.Increment(ref _errors); }

        // NESTED hits re-enter itn from INSIDE a hit: extra hits (itn calls itself once for the main hit, then once
        // per extra hit, with copies of the same DamageInfo) and on-hit effects like a relic's "+X% of damage as
        // Chaos". The outer before/after then already contains the inner damage, and the inner call is measured
        // too → counted twice. Each frame collects what nested calls on the SAME unit removed (the NEAREST
        // enclosing frame on that unit, so a chain T → U → T is handled); the outer hit keeps only its own part.
        var stack = _stack ??= new List<HitFrame>(8);
        var frame = new HitFrame { Target = target };
        stack.Add(frame);
        try { _original(di, method); } // ALWAYS run the game's own code
        finally { stack.RemoveAt(stack.Count - 1); }

        try
        {
            if (hc == IntPtr.Zero || before < 0f) return;
            double total = before - *(float*)(hc + Off.HpCurrent);   // this call's HP change, nested hits included
            if (total > 0)
                for (int i = stack.Count - 1; i >= 0; i--)
                    if (stack[i].Target == target) { stack[i].Nested += total; break; }
            double dmg = total - frame.Nested;     // this hit's OWN damage
            if (dmg <= 0) return; // dodge/block/immune/heal — nothing dealt
            IntPtr attacker = *(IntPtr*)(di + Off.DiAttacker);
            float origin = *(float*)(di + Off.DiOriginDamage);
            bool crit = *(byte*)(di + Off.DiIsCritical) != 0;
            bool redistributed = *(byte*)(di + Off.DiIsRedistributed) != 0;
            int attr = *(int*)(di + Off.DiAttribute);
            int src = *(int*)(di + Off.DiSource);
            SkillTraits(*(IntPtr*)(di + Off.DiSkillCache), out int type, out bool baseAtk);
            int stageKey = klass == _monsterKlass ? StageKeyOf(target) : -1;
            int atkHero = AttackerHeroKey(attacker);
            lock (Gate)
            {
                if (klass == _heroKlass)
                {
                    int key = HeroKeyOf(target);
                    if (!Taken.TryGetValue(key, out var acc)) Taken[key] = acc = new Acc();
                    acc.Add(dmg, origin, crit, baseAtk, redistributed, type, attr, src);
                }
                else
                {
                    Total.Add(dmg, origin, crit, baseAtk, redistributed, type, attr, src);
                    Credit(attacker).Add(dmg, origin, crit, baseAtk, redistributed, type, attr, src);
                    if (stageKey > 0)
                    {
                        if (!Stages.TryGetValue(stageKey, out var st)) Stages[stageKey] = st = new StageAcc();
                        st.Total.Add(dmg, origin, crit, baseAtk, redistributed, type, attr, src);
                        if (atkHero != int.MinValue)
                        {
                            if (!st.Heroes.TryGetValue(atkHero, out var ha)) st.Heroes[atkHero] = ha = new Acc();
                            ha.Add(dmg, origin, crit, baseAtk, redistributed, type, attr, src);
                        }
                    }
                }
            }
        }
        catch { Interlocked.Increment(ref _errors); }
    }

    /// <summary>EDamageType flags + base-attack from the hit's skill — exactly what DamageInfo's own getters do
    /// in 1.4.0. No skill (status DOT, reflect) → type 0, not a base attack.</summary>
    private static unsafe void SkillTraits(IntPtr skillCache, out int type, out bool baseAtk)
    {
        type = 0; baseAtk = false;
        IntPtr info = skillCache == IntPtr.Zero ? IntPtr.Zero : *(IntPtr*)(skillCache + Off.SkillInfo);
        if (info == IntPtr.Zero) return;
        type = *(int*)(info + Off.SkillDeliveryType);
        baseAtk = *(int*)(info + Off.SkillActivationType) == 0;
    }

    /// <summary>The stage a monster belongs to, or -1 when the read is implausible.</summary>
    private static unsafe int StageKeyOf(IntPtr monster)
    {
        int k = *(int*)(monster + Off.MonsterStageKey);
        return k > 0 && k < 10_000_000 ? k : -1;
    }

    /// <summary>HeroKey of a hero attacker; int.MinValue for anything else (credited only to `others`).</summary>
    private static int AttackerHeroKey(IntPtr attacker)
    {
        if (attacker == IntPtr.Zero || IL2CPP.il2cpp_object_get_class(attacker) != _heroKlass) return int.MinValue;
        return HeroKeyOf(attacker);
    }

    private static unsafe int HeroKeyOf(IntPtr hero)
    {
        IntPtr cache = *(IntPtr*)(hero + Off.HeroCache);
        IntPtr info = cache == IntPtr.Zero ? IntPtr.Zero : *(IntPtr*)(cache + Off.RuntimeInfo);
        return info == IntPtr.Zero ? -1 : *(int*)(info + Off.HeroKey);
    }

    /// <summary>The accumulator for this attacker: a Hero → by HeroKey; anything else → by its class name
    /// (none seen live in 1.3.2 — summons attack AS their hero — but kept so nothing is silently dropped).</summary>
    private static unsafe Acc Credit(IntPtr attacker)
    {
        if (attacker == IntPtr.Zero) return Bucket(Others, "<none>");
        IntPtr klass = IL2CPP.il2cpp_object_get_class(attacker);
        if (klass == _heroKlass)
        {
            int key = HeroKeyOf(attacker);
            if (!Heroes.TryGetValue(key, out var acc)) Heroes[key] = acc = new Acc();
            return acc;
        }
        if (!KlassName.TryGetValue(klass, out var name))
        {
            name = Marshal.PtrToStringAnsi(IL2CPP.il2cpp_class_get_name(klass)) ?? "?";
            KlassName[klass] = name;
            _log.LogInfo($"non-hero attacker class seen: {name}");
        }
        return Bucket(Others, name);
    }

    private static Acc Bucket(Dictionary<string, Acc> d, string k)
    {
        if (!d.TryGetValue(k, out var acc)) d[k] = acc = new Acc();
        return acc;
    }

    private static void Write()
    {
        if (Interlocked.Exchange(ref _writing, 1) == 1) return;   // previous tick still writing: skip this one
        try
        {
            object doc;
            lock (Gate)
            {
                var heroes = new Dictionary<string, object>();
                foreach (var kv in Heroes) heroes[kv.Key.ToString()] = kv.Value.Snapshot();
                var others = new Dictionary<string, object>();
                foreach (var kv in Others) others[kv.Key] = kv.Value.Snapshot();
                var taken = new Dictionary<string, object>();
                foreach (var kv in Taken) taken[kv.Key.ToString()] = kv.Value.Snapshot();
                var stages = new Dictionary<string, object>();
                foreach (var kv in Stages)
                {
                    var sh = new Dictionary<string, object>();
                    foreach (var h in kv.Value.Heroes) sh[h.Key.ToString()] = h.Value.Snapshot();
                    stages[kv.Key.ToString()] = new { total = kv.Value.Total.Snapshot(), heroes = sh };
                }
                doc = new
                {
                    v = FormatVersion, plugin = Version, pid = Pid,
                    ts = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(), started = StartMs,
                    errors = Interlocked.Read(ref _errors), total = Total.Snapshot(), heroes, others,
                    taken,   // 0.4: damage TAKEN per victim hero (additive — v stays 1)
                    stages,  // 0.6: dealt per target stage key {total, heroes} (additive — v stays 1)
                };
            }
            string tmp = _outPath + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(doc));
            File.Move(tmp, _outPath, true);
        }
        catch (Exception e)
        {
            _log.LogWarning($"write failed: {e.Message}");
        }
        finally
        {
            Interlocked.Exchange(ref _writing, 0);
        }
    }
}
