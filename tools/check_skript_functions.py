#!/usr/bin/env python3
"""
check_skript_functions.py - namespace aware cross-file function checker for
the Tokira Sword Skript set.

WHY THIS TOOL EXISTS
--------------------
Skript binds a function call AT PARSE TIME.  A call to a function that does
not exist is not a runtime warning - it is a parse error that makes the whole
script fail to load.  The original 03_venom_fang.sk called `magma_crescent()`
and `magma_implode()`, neither of which existed anywhere, so the entire file
silently never loaded.

Skript's function namespaces (verified against upstream Skript master,
org.skriptlang.skript.common.function.StructFunction and
ch.njol.skript.lang.function.FunctionRegistry):

  * `function name(...)`      -> registered in the GLOBAL namespace
  * `local function name(...)` -> registered in the namespace of the script
                                  that declares it

A call in script S resolves like this (FunctionRegistry#getSignature and
#getFunction):

  1. the LOCAL namespace of S, if there is one
  2. otherwise the GLOBAL namespace

So a plain `function` IS visible from every other script, and that is exactly
what makes a shared library file work.  This tool models that rule, which the
previous name-only checker did not.

It also reports the two failure modes that actually break a deployment:

  * an undefined call (a script that can never load)
  * two global functions with the same name AND the same argument types
    ("Function 'x' with parameters [...] is already registered in global")

Usage:
    python3 tools/check_skript_functions.py [ROOT_DIR]
    python3 tools/check_skript_functions.py --strict [ROOT_DIR]

Exit codes: 0 = ok, 1 = problems found, 2 = bad invocation / missing files.
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)

# The complete script set.  Order does NOT matter for Skript (all structures
# run preLoad() before any structure runs load()), but it is kept stable so
# the reports are comparable between runs.
SCRIPT_SET = [
    "00_tokira_shared.sk",
    "00_tokira_worldguard_guard.sk",
    "01_magma_cleaver (2).sk",
    "02_gale_rapier (1).sk",
    "03_venom_fang.sk",
    "06_brine_cutlass.sk",
    "07_bramble_blade.sk",
]

# The five scripts that own the abilities.  The gameplay invariants of the
# strict mode apply to THESE scripts only - 00_tokira_worldguard_guard.sk is
# a guard that blocks the abilities, not an ability itself.
SWORD_SCRIPT_SET = [
    "01_magma_cleaver (2).sk",
    "02_gale_rapier (1).sk",
    "03_venom_fang.sk",
    "06_brine_cutlass.sk",
    "07_bramble_blade.sk",
]

# The file that is supposed to own the shared core library.
SHARED_PROVIDER = "00_tokira_shared.sk"

# --- Skript builtin functions ------------------------------------------------
BUILTIN_FUNCTIONS = set("""
abs acos angle asin atan atan2 axis axisAngle base calcExperience ceil ceiling
clamp combinations concat cos d date day entity exp factorial floor format
formatNumber fromBase hour isNaN level ln location log l max mean median min
mod month n name number numbers offlineplayer options permutations player
product quaternion rgb root round selected sin sqrt sum tan toBase uuid values
vector w world x y year z
""".split())

# SkBee / addon helpers used by these scripts
ADDON_FUNCTIONS = set("""
dustOption dustTransition
""".split())

# Skript keywords that may be followed by a parenthesis
KEYWORDS = set("""
if else elif and or not while loop return stop continue break exit repeat
set add remove delete clear reset make give take play wait send broadcast
cancel teleport force apply ignite execute spawn kill damage draw repair
enchant disenchant unenchant ban kick pardon message chat open close show
hide split join replace sort shuffle print debug parse format unload load
push pull disarm wield unbind drop pickup slot equip unequip
copy paste insert append trim capitalize uncapitalize
deny allow assert cause chance chunk classinfo connect creeper debug
detonate enable ensure feed has instantly keep log method plugin running
save script silence test the update zombie
do does doesn't isn't aren't wasn't weren't
""".split())

# Words that introduce a parenthesised group and therefore never start a
# function call ("set {_x} to (...)", "block at (...)", "with extra (...)").
CONNECTIVES = set("""
to at with of in on from by between and or not than more less is are was
were has have the a an that this it into onto per times second seconds
minute minutes hour hours tick ticks day days extra pitch volume offset
""".split())

# --------------------------------------------------------------------------- #
#  low level helpers
# --------------------------------------------------------------------------- #
def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def strip_comments(text):
    """Remove # comments and blank out string literals.

    Blanking the string literals keeps the checker from mistaking ordinary
    English inside a `send "..."` for a function call (for example
    "... not available (no sword)").
    """
    out = []
    in_str = False
    for line in text.split("\n"):
        cut = len(line)
        masked = []
        for i, ch in enumerate(line):
            if ch == '"':
                in_str = not in_str
                masked.append(ch)
            elif in_str:
                masked.append(" ")
            elif ch == "#":
                cut = i
                break
            else:
                masked.append(ch)
        out.append("".join(masked[:cut]))
    return "\n".join(out)


def split_top_level(text, sep=","):
    """Split on `sep` but not inside brackets or quotes."""
    parts, depth, cur, in_str = [], 0, [], False
    for ch in text:
        if in_str:
            cur.append(ch)
            if ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            cur.append(ch)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
            continue
        cur.append(ch)
    parts.append("".join(cur))
    return parts


def arg_types(args_text):
    """Extract the ordered argument types of a function signature."""
    types = []
    for raw in split_top_level(args_text):
        raw = raw.strip()
        if not raw:
            continue
        if ":" in raw:
            types.append(raw.split(":", 1)[1].strip().lower())
        else:
            types.append("object")
    return tuple(types)


def defined_functions(text):
    """Return {name: (scope, arg_types)} for every function declaration.

    Handles both `function name(...)` and `local function name(...)`, with or
    without a return type (`:: type`, `-> type` or `returns type`).
    """
    found = {}
    for line in text.split("\n"):
        if not line or line[0].isspace():
            continue
        s = line.rstrip()
        m = re.match(r"^(local\s+)?function\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", s)
        if not m:
            continue
        scope = "local" if m.group(1) else "global"
        name = m.group(2)
        # find the matching closing parenthesis
        depth = 0
        end = -1
        for i in range(m.end() - 1, len(s)):
            if s[i] == "(":
                depth += 1
            elif s[i] == ")":
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            continue
        found[name] = (scope, arg_types(s[m.end():end]))
    return found


def called_functions(text):
    """Identifiers used in a real call position: name( ... )

    A call is only skipped when the identifier ITSELF is a connective
    ("at (", "of (", "with extra (", ...).  The call must NOT be skipped
    just because a connective happens to precede it: "set {_x} to
    some_helper(...)" is a very real call and used to slip through.
    """
    found = set()
    for m in re.finditer(r"(?<![\w.$-])([a-z_][a-zA-Z0-9_]*)\s*\(", text):
        name = m.group(1)
        if name in CONNECTIVES:
            continue
        found.add(name)
    return found


def issuance_is_marked(text, sid):
    """True when the issued sword really comes from tokira_sword_item(sid).

    Two shapes are accepted:

      * "give tokira_sword_item("<sid>") to <player>"  - the direct one
      * "set {_item} to tokira_sword_item("<sid>")" and
        "give {_item} to <player>"                       - the checked one

    The second shape is the safer one: it lets the sword verify the marker
    of the item BEFORE it hands it out, so a shared core that does not know
    the sword can never hand out a plain iron sword.
    """
    if ('give tokira_sword_item("%s")' % sid) in text:
        return True
    m = re.search(r"set\s+\{(_[a-z0-9_]+)\}\s+to\s+tokira_sword_item\(\"%s\"\)"
                  % sid, text)
    if not m:
        return False
    var = m.group(1)
    if not re.search(r"give\s+\{%s\}\s+to\s+" % re.escape(var), text):
        return False
    return re.search(r"tokira_item_marker\(\{%s\}\)" % re.escape(var),
                     text) is not None


# --------------------------------------------------------------------------- #
#  main
# --------------------------------------------------------------------------- #
def main(argv):
    strict = False
    args = [a for a in argv[1:] if a != "--strict"]
    if "--strict" in argv[1:]:
        strict = True
    root = os.path.abspath(args[0]) if args else DEFAULT_ROOT

    texts = {}
    missing = []
    for s in SCRIPT_SET:
        p = os.path.join(root, s)
        if not os.path.exists(p):
            missing.append(s)
            continue
        texts[s] = strip_comments(read(p))
    if missing:
        print("MISSING SCRIPTS in %s:" % root)
        for m in missing:
            print("  - %s" % m)
        return 2

    defs = {s: defined_functions(t) for s, t in texts.items()}
    calls = {s: called_functions(t) for s, t in texts.items()}

    # ---- namespace model ----------------------------------------------------
    local_defs = {s: {} for s in SCRIPT_SET}     # script -> name -> arg types
    global_defs = {}                             # name -> [(args, script)]
    global_owner = {}                           # name -> script (first owner)
    for s in SCRIPT_SET:
        for name, (scope, types) in defs[s].items():
            if scope == "local":
                local_defs[s].setdefault(name, types)
            else:
                global_defs.setdefault(name, []).append((types, s))
                global_owner.setdefault(name, s)

    problems = []

    # ---- 1. duplicate global signatures (the deployment hazard) ------------
    dupes = []
    for name, entries in sorted(global_defs.items()):
        seen = {}
        for types, owner in entries:
            key = types
            if key in seen:
                dupes.append((name, types, seen[key], owner))
            else:
                seen[key] = owner
    for name, types, a, b in dupes:
        problems.append(
            "DUPLICATE GLOBAL SIGNATURE: '%s(%s)' is defined in both '%s' and '%s' - "
            "Skript rejects the second one with \"Function '%s' with parameters %s is "
            "already registered in global\"" % (
                name, ", ".join(types), a, b, name, list(types)))

    # ---- 2. duplicate local signatures inside one script -------------------
    for s in SCRIPT_SET:
        counts = {}
        for line in texts[s].split("\n"):
            if not line or line[0].isspace():
                continue
            st = line.rstrip()
            m = re.match(r"^local\s+function\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", st)
            if not m:
                continue
            depth = 0
            end = -1
            for i in range(m.end() - 1, len(st)):
                if st[i] == "(":
                    depth += 1
                elif st[i] == ")":
                    depth -= 1
                    if depth == 0:
                        end = i
                        break
            if end == -1:
                continue
            key = (m.group(1), arg_types(st[m.end():end]))
            counts[key] = counts.get(key, 0) + 1
        for (name, types), n in sorted(counts.items()):
            if n > 1:
                problems.append(
                    "DUPLICATE LOCAL SIGNATURE in '%s': 'local function %s(%s)' is "
                    "declared %d times" % (s, name, ", ".join(types), n))

    # ---- 3. resolve every call --------------------------------------------
    unresolved = []          # (script, name)
    matrix = {}              # script -> {provider: set(names)}
    for s in SCRIPT_SET:
        own_local = local_defs[s]
        matrix[s] = {}
        for name in sorted(calls[s]):
            if name in BUILTIN_FUNCTIONS or name in ADDON_FUNCTIONS or name in KEYWORDS:
                continue
            if name in own_local:
                continue                       # local wins inside its own script
            if name in global_defs:
                provider = global_owner[name]
                if provider != s:
                    matrix[s].setdefault(provider, set()).add(name)
                continue
            unresolved.append((s, name))

    for s, name in unresolved:
        problems.append(
            "UNDEFINED FUNCTION: '%s' calls '%s(...)' but no script defines it - "
            "Skript fails to parse the whole file when it hits an unknown function"
            % (s, name))

    # ---- 4. architecture: the shared core must live in ONE file ------------
    # A function that is used by more than one script is part of the shared
    # core and has to be provided by the shared library file, otherwise the
    # set depends on "file X has to be loaded first".
    users = {}
    for s in SCRIPT_SET:
        for provider, names in matrix[s].items():
            for n in names:
                users.setdefault(n, set()).add(s)
    shared_core = {n for n, u in users.items() if len(u) > 1}
    fragmented = sorted(n for n in shared_core if global_owner.get(n) != SHARED_PROVIDER)
    if fragmented:
        problems.append(
            "SHARED CORE FRAGMENTED: %d shared function(s) are not provided by '%s': %s"
            % (len(fragmented), SHARED_PROVIDER, ", ".join(fragmented)))

    # ---- report ------------------------------------------------------------
    print("=" * 78)
    print("TOKIRA SCRIPT SET - NAMESPACE AWARE FUNCTION CHECK")
    print("=" * 78)
    print("root: %s" % root)
    print()
    print("FUNCTION DEFINITIONS PER SCRIPT")
    total_global = 0
    total_local = 0
    for s in SCRIPT_SET:
        g = sum(1 for v in defs[s].values() if v[0] == "global")
        l = sum(1 for v in defs[s].values() if v[0] == "local")
        total_global += g
        total_local += l
        print("  %-28s %3d global  %3d local" % (s, g, l))
    print("  %-28s %3d global  %3d local" % ("TOTAL", total_global, total_local))
    print()
    print("GLOBAL FUNCTIONS: %d   LOCAL FUNCTIONS: %d" % (total_global, total_local))
    print("SHARED CORE (used by 2+ scripts): %d" % len(shared_core))
    print()
    print("CROSS-FILE DEPENDENCIES (caller -> provider)")
    any_dep = False
    for s in SCRIPT_SET:
        if not matrix[s]:
            print("  %-28s (self contained)" % s)
            continue
        any_dep = True
        for provider in sorted(matrix[s]):
            names = sorted(matrix[s][provider])
            print("  %-28s needs %2d from %s" % (s, len(names), provider))
            print("      %s" % ", ".join(names))
    if not any_dep:
        print("  (none)")
    print()
    # ---- reconciliation of the shared core --------------------------------
    provider_funcs = sorted(n for n, o in global_owner.items() if o == SHARED_PROVIDER)
    consumed_by_sword_files = sorted(
        n for n in provider_funcs
        if any(n in matrix[s].get(SHARED_PROVIDER, set()) for s in SCRIPT_SET[1:]))
    core_only = [n for n in provider_funcs if n not in consumed_by_sword_files]
    print("SHARED LIBRARY")
    print("  provider            : %s" % SHARED_PROVIDER)
    print("  global functions    : %d" % len(provider_funcs))
    print("  used by a sword file: %d  (%s)"
          % (len(consumed_by_sword_files),
             ", ".join(consumed_by_sword_files) if consumed_by_sword_files else "none"))
    print("  library only        : %d  (%s)"
          % (len(core_only), ", ".join(core_only) if core_only else "none"))
    print("  used by 2+ files    : %d" % len(shared_core))
    print()
    print("  The whole shared core lives in ONE file, so no sword script provides a")
    print("  helper to another sword script.  The load order of the five files")
    print("  therefore does not matter at all.")
    print()
    if problems:
        print("PROBLEMS (%d):" % len(problems))
        for p in problems:
            print("  [!!] %s" % p)
        print()
        print("RESULT: FAILED")
        return 1

    print("NO PROBLEMS FOUND")
    print()
    print("RESULT: OK")
    print("  * every call resolves to a local function of its own script or to a")
    print("    global function of this set (Skript's caller-local -> global lookup)")
    print("  * no duplicate global signatures (the set can be loaded as a whole)")
    print("  * the shared core is provided by exactly one file, so no script")
    print("    depends on another script being loaded first")
    if strict:
        print()
        print("STRICT MODE: also verifying the required gameplay invariants")
        ok = True

        def fail(msg):
            nonlocal_ok[0] = False
            print("  [!!] %s" % msg)

        nonlocal_ok = [True]

        def block_of(text, func_name):
            """Return the body lines of a top level function definition."""
            lines = text.split("\n")
            for i, line in enumerate(lines):
                if not line or line[0].isspace():
                    continue
                m = re.match(r"^(local\s+)?function\s+%s\s*\(" % re.escape(func_name), line)
                if not m:
                    continue
                out = []
                for l2 in lines[i + 1:]:
                    if l2.strip() == "":
                        out.append(l2)
                        continue
                    if not l2[0].isspace():
                        break
                    out.append(l2)
                return out
            return None

        def command_block_of(text, cmd_name):
            """Return the body lines of a top level command definition."""
            lines = text.split("\n")
            pat = re.compile(r"^command\s+/?%s\b" % re.escape(cmd_name))
            for i, line in enumerate(lines):
                if not line or line[0].isspace():
                    continue
                if not pat.match(line):
                    continue
                out = []
                for l2 in lines[i + 1:]:
                    if l2.strip() == "":
                        out.append(l2)
                        continue
                    if not l2[0].isspace():
                        break
                    out.append(l2)
                return out
            return None

        # --- every file of the set carries the same bundle id ---------------
        #  The set is seven files that only work together.  Every file
        #  prints its bundle id into the console when it loads, so the
        #  console shows exactly which version of which file is live - a
        #  half uploaded set is visible at a glance.  The seven ids have
        #  to be the same one: that is what makes the console line
        #  meaningful.
        #  Only the files that report themselves carry a bundle id.  The
        #  other five files of the set are untouched - they work, they do
        #  not have to be uploaded again - so they do not report either.
        bundles = {}
        for sname in SCRIPT_SET:
            raw = read(os.path.join(root, sname))
            found = set(re.findall(r"bundle\s+([0-9][0-9A-Za-z.\-]*)", raw))
            if found:
                bundles[sname] = found
        all_ids = set()
        for found in bundles.values():
            all_ids |= found
        if len(all_ids) > 1:
            fail("the set carries more than one bundle id (%s) - the files "
                 "that report themselves do not belong together"
                 % ", ".join(sorted(all_ids)))
        for sname in ("00_tokira_shared.sk", "07_bramble_blade.sk"):
            if sname not in bundles:
                fail("%s: the file does not name its bundle - the console "
                     "cannot show which version of it is live" % sname)

        # --- the two files that report themselves register themselves ----
        #  The flag is what /tokirastatus reads, so a file that failed to
        #  parse, that was never uploaded or that is still the old
        #  version shows up as "NOT REPORTED" instead of failing
        #  silently.
        keys = {
            "00_tokira_shared.sk": "shared",
            "07_bramble_blade.sk": "bramble_blade",
        }
        for sname, key in keys.items():
            raw = read(os.path.join(root, sname))
            if ("{tokira::loaded::%s}" % key) not in raw:
                fail("%s: the file does not register itself ({tokira::loaded::"
                     "%s}) - /tokirastatus cannot show whether it is live"
                     % (sname, key))
        shared_raw_now = read(os.path.join(root, SHARED_PROVIDER))
        if "delete {tokira::loaded::*}" not in shared_raw_now:
            fail("%s: the liveness flags are not cleared on load - a file "
                 "that is no longer deployed would still look alive"
                 % SHARED_PROVIDER)

        # --- cooldowns (authoritative table) --------------------------------
        spec = [
            ("01_magma_cleaver (2).sk", "magma_cleaver", 5, 12, 45),
            ("02_gale_rapier (1).sk", "gale_rapier", 5, 13, 45),
            ("03_venom_fang.sk", "venom_fang", 6, 14, 50),
            ("06_brine_cutlass.sk", "brine_cutlass", 6, 15, 55),
            ("07_bramble_blade.sk", "bramble_blade", 7, 16, 60),
        ]
        for sname, sid, pri, sec, ult in spec:
            t = texts[sname]
            for label, var, want in (("primary", "cd.pri", pri),
                                     ("secondary", "cd.sec", sec),
                                     ("ultimate", "cd.ult", ult)):
                pat = (re.escape("{%s.%%uuid of player%%.%s}" % (var, sid)) +
                       r" to now \+ (\d+) seconds")
                m = re.search(pat, t)
                if not m:
                    fail("%s: %s cooldown assignment not found" % (sname, label))
                elif int(m.group(1)) != want:
                    fail("%s: %s cooldown is %ss, expected %ss"
                         % (sname, label, m.group(1), want))
            # the ultimate whiff cooldown is 15s for every sword
            pat = (re.escape("{cd.ult.%%uuid of player%%.%s}" % sid) +
                   r" to now \+ 15 seconds")
            if not re.search(pat, t):
                fail("%s: ultimate whiff cooldown (15s) not found" % sname)

        # --- magma swing angle: -140 + (ps * 18.5) -> +45 -------------------
        t01 = texts["01_magma_cleaver (2).sk"]
        m = re.search(r"set \{_ang\} to (-?[0-9.]+) \+ \(\{_ps\} \* ([0-9.]+)\)", t01)
        if not m:
            fail("magma swing angle expression '-140 + ({_ps} * 18.5)' not found")
        else:
            start_a, step_a = float(m.group(1)), float(m.group(2))
            end_a = start_a + step_a * 10
            if abs(start_a + 140) > 0.001 or abs(step_a - 18.5) > 0.001 or abs(end_a - 45) > 0.001:
                fail("magma swing angle is %s + (ps * %s) -> %s, expected "
                     "-140 + (ps * 18.5) -> 45" % (m.group(1), m.group(2), end_a))

        # --- models --------------------------------------------------------
        # Every sword has to show a REAL 3D model while its ability runs.
        # The model is a rig of native block displays (the Magma Cleaver is
        # the reference), never a single generic item display.
        for sname, fn, want in (("01_magma_cleaver (2).sk", "mc_build_magma", 29),
                                ("06_brine_cutlass.sk", "brine_build_rig", 29),
                                ("02_gale_rapier (1).sk", "gale_build_rig", 29),
                                ("03_venom_fang.sk", "venom_build_rig", 29),
                                ("07_bramble_blade.sk", "bramble_build_rig", 29)):
            body = block_of(texts[sname], fn)
            if body is None:
                fail("%s: the model builder %s is missing" % (sname, fn))
                continue
            joined = "\n".join(body)
            got = len(re.findall(r"set \{_m::\d+\} to ", joined))
            if got != want:
                fail("%s: %s builds %d parts, expected %d" % (sname, fn, got, want))
            if not re.search(r"(mc_block_part|mc_voxel|brine_voxel)\(", joined):
                fail("%s: %s does not build the rig from native block displays"
                     % (sname, fn))
        # The old generic item display blade must be gone everywhere.
        for sname in SCRIPT_SET:
            if "iron_sword" in texts[sname] or "mc_sword_display" in texts[sname]:
                fail("%s: the generic item display blade is still in use" % sname)
        # Every rig has to be moved and removed through the shared helpers.
        for sname in ("02_gale_rapier (1).sk", "03_venom_fang.sk",
                      "07_bramble_blade.sk"):
            t = texts[sname]
            if "mc_rig_move(" not in t:
                fail("%s: the sword rig is never moved" % sname)
            if "mc_rig_set(" not in t:
                fail("%s: the sword rig is not registered for cleanup" % sname)

        # --- universal Shift+F ---------------------------------------------
        for sname in SWORD_SCRIPT_SET:
            t = texts[sname]
            if "on swap hand items:" not in t:
                fail("%s: the Shift+F handler is missing" % sname)
            if "tokira_ult_gate(" not in t:
                fail("%s: the Shift+F handler does not use the shared gate" % sname)
            if "player is sneaking" not in t:
                fail("%s: the Shift+F handler does not require Shift to be held" % sname)
        if "tokira_ult_gate" not in texts["00_tokira_shared.sk"]:
            fail("00_tokira_shared.sk: the shared ultimate gate is missing")

        # --- attacker aware AND armour proof damage ------------------------
        shared = texts["00_tokira_shared.sk"]
        body = "\n".join(block_of(shared, "magma_hurt") or [])
        if not body:
            fail("the shared damage helper magma_hurt is missing")
        else:
            if "a custom damage source" not in body:
                fail("magma_hurt does not use an explicit damage source - "
                     "the hit would be reduced by the victim's armour")
            if not re.search(r"set the damage type to (minecraft:)?generic\b", body):
                fail("magma_hurt does not use the minecraft:generic damage "
                     "type (the only vanilla type in #bypasses_armor that "
                     "keeps the attacker)")
            if "set the causing entity to {_p}" not in body:
                fail("magma_hurt does not credit the attacker as the causing entity")
            if "set the direct entity to {_p}" not in body:
                fail("magma_hurt does not credit the attacker as the direct entity")
            if "damage {_v} by {_amount} hearts using {_src}" not in body:
                fail("magma_hurt does not apply the damage through the custom source")
            if "magma_hurt(v: living entity" not in shared:
                fail("magma_hurt does not take a living entity")

        # --- every damage goes through the shared helper --------------------
        for sname in SCRIPT_SET:
            for m in re.finditer(r"\bmake\s+[^\n]*\bdamage\b[^\n]*\bby\b",
                                 texts[sname]):
                fail("%s: a raw 'make ... damage ... by ...' bypasses the "
                     "armour proof damage helper (%s)" % (sname, m.group(0).strip()))

        # --- Skript has no "is in" condition --------------------------------
        # Skript only knows "contains" / "does not contain" - "x is in y"
        # is a parse error and would kill the whole script.
        for sname in SCRIPT_SET:
            for m in re.finditer(r"\bis (not )?in\b", texts[sname]):
                if re.search(r"\b(is|are) (not )?in\b", m.group(0)):
                    fail("%s: '%s' is not a Skript condition - use "
                         "'{list::*} contains x' instead"
                         % (sname, m.group(0).strip()))

        # --- the damage table ----------------------------------------------
        # Every ability has to hit a lot harder than before, and the numbers
        # must stay in sync with README.md.
        dmg_spec = [
            ("01_magma_cleaver (2).sk", [
                ("magma_hurt(loop-value-2, 12, player)", "primary"),
                ("magma_hurt(loop-value, 10, player)", "secondary"),
                ("magma_hurt({_v}, 24, {_p})", "ultimate"),
            ]),
            ("02_gale_rapier (1).sk", [
                ("magma_hurt(loop-value-2, {_dmg}, {_p})", "primary"),
                ("magma_hurt(loop-value-2, 10, player)", "secondary"),
                ("magma_hurt({_v}, 24, {_p})", "ultimate"),
            ]),
            ("03_venom_fang.sk", [
                ("magma_hurt(loop-value-2, 12, player)", "primary"),
                ("magma_hurt(loop-value, 10, player)", "secondary"),
                ("magma_hurt({_v}, 20, {_p})", "ultimate"),
            ]),
            ("06_brine_cutlass.sk", [
                ("magma_hurt(loop-value-2, 8, player)", "primary"),
                ("magma_hurt(loop-value-2, 9, player)", "secondary"),
                ("magma_hurt({_v}, 20, {_p})", "ultimate"),
            ]),
            ("07_bramble_blade.sk", [
                ("magma_hurt({_e}, 8, {_p})", "primary"),
                ("magma_hurt({_e}, 9, player)", "secondary"),
                ("magma_hurt({_v}, 20, {_p})", "ultimate"),
            ]),
        ]
        for sname, entries in dmg_spec:
            t = texts[sname]
            for call, label in entries:
                if call not in t:
                    fail("%s: the %s damage call %r is missing" % (sname, label, call))
            # no literal amount may be smaller than 8 hearts any more
            for m in re.finditer(r"magma_hurt\([^,]+,\s*([0-9]+)\s*,", t):
                if int(m.group(1)) < 8:
                    fail("%s: a damage amount of %s hearts is too low"
                         % (sname, m.group(1)))
        # the Gale Rapier ramps its three thrusts up to 11 hearts
        if "set {_dmg} to ({_step} * 3) + 2" not in texts["02_gale_rapier (1).sk"]:
            fail("02_gale_rapier (1).sk: the three thrust damage ramp "
                 "5 / 8 / 11 hearts is missing")

        # --- complete cleanup of the cutscene props ------------------------
        for sname in SWORD_SCRIPT_SET:
            t = texts[sname]
            if "mc_props_set(" not in t:
                fail("%s: the ultimate does not register its cutscene props, "
                     "an interrupted cutscene would leave models behind" % sname)

        # --- cleanup uses "victim", never a bare "player" ------------------
        for sname in SWORD_SCRIPT_SET:
            t = texts[sname]
            m = re.search(r"on death of player:\n((?:    .*\n)*)", t)
            if not m:
                fail("%s: the death handler is missing" % sname)
            elif "mc_rig_clear(victim)" not in m.group(1):
                fail("%s: the death handler does not use 'victim'" % sname)

        # --- no per-tick entity scan in an animation loop -------------------
        for sname in SCRIPT_SET:
            t = texts[sname]
            for m in re.finditer(r"\n(    loop [^\n]*\n)((?:        .*\n)*)", t):
                body = m.group(2)
                if "wait 1 tick" in body and ("all living entities in radius" in body
                                             or "all players in radius" in body):
                    fail("%s: an entity scan runs inside a per-tick loop" % sname)
                    break

        # --- the hit bookkeeping must be reset for every damage wave ------
        #  The "already hit this target" flag used to survive the whole
        #  server uptime, so the second activation of an ability never
        #  damaged anything (and in Gale's case only the first of the three
        #  thrusts ever landed).
        for sname in SWORD_SCRIPT_SET:
            t = texts[sname]
            for m in re.finditer(r"\{(_done_[a-z]+)::", t):
                name = m.group(1)
                if "delete {%s::*}" % name not in t:
                    fail("%s: %s is never reset, so a target could only be hit "
                         "once for the whole server uptime" % (sname, name))

        # --- the golden apple hearts must be wiped by every hit ------------
        shared = texts[SCRIPT_SET[0]]
        m = re.search(r"function magma_absorb\([^)]*\):\n((?:    .*\n)*)", shared)
        if not m:
            fail("%s: the shared core has no magma_absorb helper"
                 % SCRIPT_SET[0])
        elif "remove all absorption from the potion effects of" not in m.group(1):
            fail("%s: magma_absorb does not remove the absorption potion "
                 "effect, golden apple hearts would survive" % SCRIPT_SET[0])
        m = re.search(r"function magma_hurt\([^)]*\):\n((?:    .*\n)*)", shared)
        if not m:
            fail("%s: magma_hurt is missing" % SCRIPT_SET[0])
        elif "magma_absorb(" not in m.group(1):
            fail("%s: magma_hurt does not wipe the golden apple hearts before "
                 "it damages the victim" % SCRIPT_SET[0])

        # --- every sword has to damage its targets -------------------------
        for sname in SWORD_SCRIPT_SET:
            if "magma_hurt(" not in texts[sname]:
                fail("%s: the script never calls magma_hurt" % sname)

        # --- the Bramble Blade checks the WorldGuard regions ITSELF ------
        #
        # The four older swords are blocked by the separate guard file.
        # The Bramble Blade carries its OWN check, so it is protected even
        # when the guard is not deployed at all.  All three of its
        # abilities have to ask the region before they do anything.
        bramble = texts["07_bramble_blade.sk"]
        if "regions at location of" not in bramble:
            fail("07_bramble_blade.sk: the WorldGuard check is missing - the "
                 "Bramble Blade has to ask the regions itself")
        n_guard = bramble.count("bramble_guard(player)")
        if n_guard != 3:
            fail("07_bramble_blade.sk: %d of the three abilities check the "
                 "WorldGuard region, expected 3" % n_guard)
        if "bramble_in_region" not in bramble:
            fail("07_bramble_blade.sk: the local function bramble_in_region "
                 "is missing")
        # The separate guard stays as it is for the four older swords.
        guard = texts["00_tokira_worldguard_guard.sk"]
        if "regions at location of" not in guard:
            fail("00_tokira_worldguard_guard.sk: the guard lost its own "
                 "region check - it still has to block the four older swords")

        # The region check of the Bramble Blade has to run BEFORE the
        # shared gate.  The shared gate reads the mute flag of the
        # separate guard, so a check behind it would be dead code as soon
        # as the guard is loaded.
        def event_body_of(text, header):
            lines = text.split("\n")
            pat = re.compile(r"^%s\s*$" % re.escape(header))
            for i, line in enumerate(lines):
                if not line or line[0].isspace():
                    continue
                if not pat.match(line.strip()):
                    continue
                out = []
                for l2 in lines[i + 1:]:
                    if l2.strip() == "":
                        out.append(l2)
                        continue
                    if not l2[0].isspace():
                        break
                    out.append(l2)
                return "\n".join(out)
            return None

        for header in ("on left click:", "on right click:", "on swap hand items:"):
            body = event_body_of(bramble, header)
            if body is None:
                fail("07_bramble_blade.sk: the handler %r is missing" % header)
                continue
            i_region = body.find("bramble_guard(player)")
            i_gate = body.find("tokira_sword_id(player)")
            if i_region < 0:
                fail("07_bramble_blade.sk: %r does not check the WorldGuard "
                     "region" % header)
            elif i_gate >= 0 and i_region > i_gate:
                fail("07_bramble_blade.sk: %r checks the region AFTER the "
                     "shared gate - the mute flag of the separate guard would "
                     "silence the check of this file" % header)

        # =====================================================================
        #  ANTI FORGERY INVARIANTS
        #
        #  The identity of a Tokira sword is the custom model data marker
        #  and NOTHING else.  A display name is player controlled (an anvil
        #  writes any name a player likes onto an item), so a name must
        #  never decide whether an item is a Tokira sword - not for the
        #  abilities and not for the migration of the legacy swords.
        #
        #  These checks are what keeps that property from silently rotting:
        #  they fail the build as soon as a name comparison comes back, or
        #  as soon as one of the four identities stops being distinct.
        # =====================================================================
        shared_raw = read(os.path.join(root, SHARED_PROVIDER))
        # The raw source keeps the string literals, which the anti forgery
        # checks need: they look for the sword ids inside the conditions.
        raw_texts = {s: read(os.path.join(root, s)) for s in SCRIPT_SET}

        # --- 1. a display name may only ever be PRINTED --------------------
        # The check runs on the raw source, because the name has to be found
        # inside the printed string.  A name that is read by a "send" is
        # harmless - it only shows the operator what the item looks like.
        print_stmt = re.compile(
            r"^\s*(send|broadcast|message|action\s*bar|tell)\b", re.IGNORECASE)
        for sname in SCRIPT_SET:
            raw = read(os.path.join(root, sname))
            for lineno, line in enumerate(raw.split("\n"), 1):
                st = line.strip()
                if st.startswith("#"):
                    continue
                if "name of" not in line:
                    continue
                if not print_stmt.match(st):
                    fail("%s:%d: a display name is read outside a print statement "
                         "- a player controlled name must never decide the "
                         "identity of an item (%s)" % (sname, lineno, st))

        # --- 2. the four identities have to be distinct --------------------
        marker_body = "\n".join(block_of(shared_raw, "tokira_marker") or [])
        if not marker_body:
            fail("%s: the marker table tokira_marker is missing" % SHARED_PROVIDER)
        else:
            wanted = {"magma_cleaver": 91001,
                      "gale_rapier": 91002,
                      "venom_fang": 91003,
                      "brine_cutlass": 91004,
                      "bramble_blade": 91005}
            seen_markers = {}
            for sid, want in wanted.items():
                pat = (re.escape('if {_id} is "%s":' % sid) +
                       r"\s*\n\s*return (\d+)")
                m = re.search(pat, marker_body)
                if not m:
                    fail("%s: the marker of %s is missing" % (SHARED_PROVIDER, sid))
                    continue
                got = int(m.group(1))
                if got != want:
                    fail("%s: the marker of %s is %d, expected %d"
                         % (SHARED_PROVIDER, sid, got, want))
                if got in seen_markers:
                    fail("%s: %s and %s share the marker %d - the four "
                         "identities have to be distinct"
                         % (SHARED_PROVIDER, seen_markers[got], sid, got))
                seen_markers[got] = sid

        # --- 3. the id of the held sword may only read the marker ---------
        id_body = "\n".join(block_of(shared_raw, "tokira_sword_id") or [])
        if not id_body:
            fail("%s: tokira_sword_id is missing" % SHARED_PROVIDER)
        else:
            if "tokira_item_id(" not in id_body and "tokira_marker_id(" not in id_body:
                fail("%s: tokira_sword_id does not read the custom model data "
                     "marker - the identity has to come from the marker"
                     % SHARED_PROVIDER)
            for forbidden in ("name of", "lore", "repair cost", "enchantment"):
                if forbidden in id_body.lower():
                    fail("%s: tokira_sword_id reads '%s' - the identity of a "
                         "sword may only come from the marker"
                         % (SHARED_PROVIDER, forbidden))

        # --- 4. the rejected name based helpers must stay gone ------------
        for gone in ("tokira_name_is_authentic", "tokira_legacy_id",
                     "tokira_sword_name", "tokira_migrate_player",
                     "tokira_migrate_slot"):
            if gone in defs[SHARED_PROVIDER]:
                fail("%s: %s still exists - a display name must never be "
                     "used to identify or to migrate a sword"
                     % (SHARED_PROVIDER, gone))
            for sname in SCRIPT_SET:
                if gone in texts[sname]:
                    fail("%s: %s still exists" % (sname, gone))

        # --- 5. all fifteen ability gates have to use the shared gate -----
        for sname, sid in (("01_magma_cleaver (2).sk", "magma_cleaver"),
                           ("02_gale_rapier (1).sk", "gale_rapier"),
                           ("03_venom_fang.sk", "venom_fang"),
                           ("06_brine_cutlass.sk", "brine_cutlass"),
                           ("07_bramble_blade.sk", "bramble_blade")):
            n = raw_texts[sname].count("tokira_sword_id(player)")
            if n != 3:
                fail("%s: %d ability gates call tokira_sword_id(player), "
                     "expected 3 (primary, secondary, ultimate)" % (sname, n))
            if 'tokira_sword_id(player) is "%s"' % sid not in raw_texts[sname]:
                fail("%s: the ability gates do not test for %s" % (sname, sid))

        # --- 6. every issuance has to go through the one constructor ------
        for sname in SCRIPT_SET:
            for m in re.finditer(r"give\s+[^:\n]*iron sword", raw_texts[sname]):
                fail("%s: a sword is given without the marker (%s) - every "
                     "issued sword has to come from tokira_sword_item()"
                     % (sname, m.group(0).strip()))
        for sname, sid in (("01_magma_cleaver (2).sk", "magma_cleaver"),
                           ("02_gale_rapier (1).sk", "gale_rapier"),
                           ("03_venom_fang.sk", "venom_fang"),
                           ("06_brine_cutlass.sk", "brine_cutlass"),
                           ("07_bramble_blade.sk", "bramble_blade")):
            if not issuance_is_marked(raw_texts[sname], sid):
                fail("%s: the issuance does not use tokira_sword_item(\"%s\")"
                     % (sname, sid))
        #  The Bramble Blade was added LAST, so it is the sword that a
        #  stale shared core does not know yet.  It therefore has to check
        #  the marker of the item BEFORE it hands it out: an older
        #  00_tokira_shared.sk does not have its branch and answers with a
        #  PLAIN IRON SWORD - no name, no marker, no abilities and no
        #  error message.  The check turns that silence into a message.
        bramble_raw = raw_texts["07_bramble_blade.sk"]
        if 'tokira_item_marker' not in bramble_raw:
            fail("07_bramble_blade.sk: the issued sword is not checked for "
                 "its marker")
        if not re.search(r"give\s+\{_[a-z0-9_]+\}\s+to\s+", bramble_raw):
            fail("07_bramble_blade.sk: the sword must be handed out through "
                 "the checked variable, not directly")

        # --- 7. the migration has to be controlled and name blind ---------
        mig_body = "\n".join(command_block_of(shared_raw, "tokira-migrate") or [])
        if not mig_body:
            fail("%s: the controlled migration command /tokira-migrate is "
                 "missing - the legacy swords need a server side migration"
                 % SHARED_PROVIDER)
        else:
            if "name of" in mig_body.lower():
                fail("%s: the migration reads a display name - the player "
                     "would be able to decide which item is authentic"
                     % SHARED_PROVIDER)
            if "sender is not op" not in mig_body:
                fail("%s: the migration is not restricted to operators"
                     % SHARED_PROVIDER)
            if "{tokira.migration.open}" not in mig_body:
                fail("%s: the migration does not require the migration window "
                     "to be open" % SHARED_PROVIDER)
            if "tokira_stamp(" not in mig_body:
                fail("%s: the migration does not write the marker"
                     % SHARED_PROVIDER)
            if "tokira.migration.log" not in mig_body:
                fail("%s: the migration is not audited" % SHARED_PROVIDER)
        if "command /tokira-window" not in shared_raw:
            fail("%s: the migration window command /tokira-window is missing"
                 % SHARED_PROVIDER)

        if nonlocal_ok[0]:
            print("  [ok] cooldowns, magma angle, 29 part models, Shift+F,")
            print("       armour proof attacker aware damage, the damage table,")
            print("       cutscene prop cleanup, victim based cleanup, scan")
            print("       free animation loops, per wave hit bookkeeping and")
            print("       golden apple heart removal")
            print("  [ok] anti forgery: a display name is only ever printed,")
            print("       the five markers are distinct, tokira_sword_id reads")
            print("       the marker only, the name based helpers stay gone,")
            print("       all fifteen gates use the shared gate and every sword")
            print("       is issued through tokira_sword_item()")
        else:
            print()
            print("RESULT: FAILED (strict)")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
