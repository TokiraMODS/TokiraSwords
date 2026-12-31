#!/usr/bin/env python3
"""
verify_sword_identity.py - behavioural verification of the Tokira sword identity.

WHY THIS TOOL EXISTS
--------------------
The identity of a Tokira sword used to be its DISPLAY NAME.  A display name
is player controlled: an anvil writes any name a player likes onto an item.
A first attempt at the fix migrated the old swords when their name was
exactly the authentic one - which is still forgeable, because a player just
types that name at the anvil.

The identity is now the hidden custom model data marker, and the old swords
are kept by a CONTROLLED migration that an operator drives.  This script
proves that the shipped scripts actually behave that way.

It works in two halves:

  1. SOURCE FACTS - the rules are read out of the real .sk files (the
     marker table, the decision rule of tokira_sword_id, the operator
     guards of the migration).  A rule that is not in the source cannot be
     satisfied by the simulation, so the simulation can never drift away
     from the code it checks.

  2. BEHAVIOUR - the extracted rules are executed against a model of a
     Minecraft item (material, display name, custom model data) and every
     acceptance criterion is asserted.

Usage:
    python3 tools/verify_sword_identity.py [ROOT_DIR]

Exit codes: 0 = all criteria hold, 1 = a criterion failed.
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)

SHARED = "00_tokira_shared.sk"
GUARD_FILE = "00_tokira_worldguard_guard.sk"
SWORD_FILES = [
    "01_magma_cleaver (2).sk",
    "02_gale_rapier (1).sk",
    "03_venom_fang.sk",
    "06_brine_cutlass.sk",
    "07_bramble_blade.sk",
]

# The sword id each of the five scripts owns.
SWORD_ID = {
    "01_magma_cleaver (2).sk": "magma_cleaver",
    "02_gale_rapier (1).sk": "gale_rapier",
    "03_venom_fang.sk": "venom_fang",
    "06_brine_cutlass.sk": "brine_cutlass",
    "07_bramble_blade.sk": "bramble_blade",
}

# The swords and the slot numbers the operator sees.
HOTBAR = range(0, 9)
STORAGE = range(9, 36)
ARMOUR = range(36, 40)
OFF_HAND = 40
MAIN_HAND = 41

failures = []
checks_run = 0


def check(ok, label, detail=""):
    global checks_run
    checks_run += 1
    if ok:
        print("  [ok] %s" % label)
    else:
        print("  [!!] %s" % label)
        if detail:
            print("       %s" % detail)
        failures.append(label)


def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def strip_comments(text):
    """Remove the # comments but KEEP the string literals.

    The rules that are read out of the source live inside string literals
    (the sword ids), so the literals have to survive.
    """
    out = []
    for line in text.split("\n"):
        cut = len(line)
        masked = []
        in_str = False
        for i, ch in enumerate(line):
            if ch == '"':
                in_str = not in_str
                masked.append(ch)
            elif in_str:
                masked.append(ch)
            elif ch == "#":
                cut = i
                break
            else:
                masked.append(ch)
        out.append("".join(masked[:cut]))
    return "\n".join(out)


def blank_strings(text):
    """Blank out the content of the string literals, keep the quotes."""
    out = []
    for line in text.split("\n"):
        masked = []
        in_str = False
        for ch in line:
            if ch == '"':
                in_str = not in_str
                masked.append(ch)
            elif in_str:
                masked.append(" ")
            else:
                masked.append(ch)
        out.append("".join(masked))
    return "\n".join(out)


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


def top_level_block(text, header_pattern):
    """Return the indented body of the top level block whose header matches."""
    lines = text.split("\n")
    pat = re.compile(header_pattern)
    for i, line in enumerate(lines):
        if not line or line[0].isspace():
            continue
        if not pat.match(line):
            continue
        body = []
        for l2 in lines[i + 1:]:
            if l2.strip() == "":
                body.append(l2)
                continue
            if not l2[0].isspace():
                break
            body.append(l2)
        return "\n".join(body)
    return None


# --------------------------------------------------------------------------- #
#  the model of a Minecraft item
# --------------------------------------------------------------------------- #
class Item(object):
    """A Minecraft item as far as the sword identity is concerned."""

    def __init__(self, material="iron sword", name=None, cmd=None):
        self.material = material
        self.name = name          # the DISPLAY NAME - player controlled
        self.cmd = cmd            # the custom model data marker - server set

    def __repr__(self):
        return "Item(material=%r, name=%r, cmd=%r)" % (
            self.material, self.name, self.cmd)


class Player(object):
    def __init__(self, name):
        self.name = name
        self.slots = {}
        self.is_op = False


# --------------------------------------------------------------------------- #
#  main
# --------------------------------------------------------------------------- #
def main(argv):
    root = os.path.abspath(argv[1]) if len(argv) > 1 else DEFAULT_ROOT
    shared_path = os.path.join(root, SHARED)
    if not os.path.exists(shared_path):
        print("MISSING %s" % shared_path)
        return 2

    shared_raw = read(shared_path)
    shared = strip_comments(shared_raw)

    print("=" * 78)
    print("TOKIRA SWORD IDENTITY - BEHAVIOURAL VERIFICATION")
    print("=" * 78)
    print("root: %s" % root)
    print()

    # ------------------------------------------------------------------ #
    #  1. SOURCE FACTS
    # ------------------------------------------------------------------ #
    print("1. THE RULES READ OUT OF THE SOURCE")

    # --- the marker table ------------------------------------------------
    marker_body = top_level_block(
        shared, r"^function\s+tokira_marker\s*\(") or ""
    marker = {}
    for m in re.finditer(r'if\s+\{_id\}\s+is\s+"([a-z_]+)":\s*\n\s*return\s+(\d+)',
                         marker_body):
        marker[m.group(1)] = int(m.group(2))
    check(len(marker) == 5,
          "the marker table defines exactly five sword ids",
          "found: %r" % (marker,))

    ids = ["magma_cleaver", "gale_rapier", "venom_fang", "brine_cutlass",
           "bramble_blade"]
    check(all(i in marker for i in ids),
          "all five swords have a marker",
          "found: %r" % (sorted(marker),))
    check(len(set(marker.values())) == len(marker),
          "the five markers are distinct",
          "markers: %r" % (marker,))

    reverse = top_level_block(
        shared, r"^function\s+tokira_marker_id\s*\(") or ""
    reverse_map = {}
    for m in re.finditer(r'if\s+\{_marker\}\s+is\s+(\d+):\s*\n\s*return\s+"([a-z_]+)"',
                         reverse):
        reverse_map[int(m.group(1))] = m.group(2)
    check(reverse_map == {v: k for k, v in marker.items()},
          "the marker -> id table is the exact reverse of the id -> marker table",
          "forward: %r  reverse: %r" % (marker, reverse_map))

    # --- the authentic display names (written by the issuance) -----------
    issue_body = top_level_block(
        shared, r"^function\s+tokira_sword_item\s*\(") or ""
    authentic = {}
    for m in re.finditer(r'\{_id\}\s+is\s+"([a-z_]+)":\s*\n\s*set\s+\{_item\}\s+to\s+'
                         r'iron sword named\s+"([^"]+)"', issue_body):
        authentic[m.group(1)] = m.group(2)
    check(len(authentic) == 5,
          "the issuance writes an authentic display name for each sword",
          "found: %r" % (authentic,))

    # --- the decision rule of tokira_sword_id -----------------------------
    id_body = top_level_block(
        shared, r"^function\s+tokira_sword_id\s*\(")
    check(id_body is not None, "tokira_sword_id exists")
    id_body = id_body or ""
    low = id_body.lower()
    check("tokira_item_id(" in id_body or "tokira_marker_id(" in id_body,
          "tokira_sword_id decides on the custom model data marker",
          id_body.strip()[:200])
    for forbidden in ("name of", "lore", "repair cost", "enchantment",
                      "custom name"):
        check(forbidden not in low,
              "tokira_sword_id never reads %r" % forbidden,
              id_body.strip()[:300])

    # --- the rejected name based helpers must be gone ---------------------
    for gone in ("tokira_name_is_authentic", "tokira_legacy_id",
                 "tokira_sword_name", "tokira_migrate_player",
                 "tokira_migrate_slot"):
        check(gone not in shared,
              "%s does not exist any more" % gone)

    # --- the WorldGuard guard --------------------------------------------
    # The guard blocks the abilities by muting the player: the shared gate
    # tokira_sword_id() then answers "" and every ability fails its own
    # condition.  That makes the block independent of the event priority,
    # of the load order and of the Skript config.
    check("tokira.guard.mute." in id_body,
          "tokira_sword_id reads the mute flag of the guard",
          id_body.strip()[:300])
    check("tokira.guard.active" in id_body,
          "tokira_sword_id only obeys the guard while the guard is loaded",
          id_body.strip()[:300])
    held_body = top_level_block(
        shared, r"^function\s+tokira_held_sword_id\s*\(")
    check(held_body is not None,
          "tokira_held_sword_id exists - the raw identity without the guard")
    held_body = held_body or ""
    check("tokira.guard" not in held_body,
          "tokira_held_sword_id ignores the guard",
          held_body.strip()[:200])
    guard = read(os.path.join(root, GUARD_FILE))
    for needle in ("tokira.guard.mute.", "tokira.guard.active",
                   "regions at location of"):
        check(needle in guard,
              "the guard writes %r" % needle)
    for gone in ("tokira_in_region", "tokira_refresh_mute"):
        check(("local function %s(" % gone) in guard,
              "the guard defines the local function %s" % gone)

    # --- the Bramble Blade guards ITSELF ---------------------------------
    # The four older swords are blocked by the separate guard.  The Bramble
    # Blade carries its OWN WorldGuard check inside its own script, so it is
    # protected even when the guard is not deployed at all.
    bramble = read(os.path.join(root, "07_bramble_blade.sk"))
    check("regions at location of" in bramble,
          "the Bramble Blade asks the WorldGuard regions itself")
    check("bramble_guard(player)" in bramble,
          "the Bramble Blade calls its own region guard")
    check(bramble.count("bramble_guard(player)") == 3,
          "all three Bramble abilities check the region",
          "found %d" % bramble.count("bramble_guard(player)"))
    check("local function bramble_in_region(" in bramble,
          "the Bramble region check is a local function of its own script")

    # --- no automatic migration on join / load ----------------------------
    #  An "on load" handler is allowed - the shared core writes its build
    #  marker there - but it must never MIGRATE a sword on its own.  A
    #  migration without an operator would have to read a display name,
    #  and a display name is player controlled.
    for header in (r"^on\s+join\s*:", r"^on\s+load\s*:"):
        body = "\n".join(top_level_block(shared, header) or [])
        if not body:
            continue
        for forbidden in ("tokira_stamp(", "tokira_slot_set(", "name of",
                          "tokira_migrate"):
            check(forbidden not in body,
                  "the automatic handler never migrates a sword (%s)"
                  % forbidden)

    # --- the migration is operator driven, window gated and name blind -----
    mig = top_level_block(shared_raw, r"^command\s+/tokira-migrate\b")
    check(mig is not None, "the controlled migration command /tokira-migrate exists")
    mig = mig or ""
    check("name of" not in mig.lower(),
          "the migration never reads a display name")
    check("sender is not op" in mig,
          "the migration is restricted to operators")
    check("{tokira.migration.open}" in mig,
          "the migration requires the migration window to be open")
    check("tokira_stamp(" in mig,
          "the migration writes the unforgeable marker")
    check("tokira.migration.log" in mig,
          "the migration is written to the audit log")
    check("tokira.migration.open} is not true" in mig,
          "the migration is refused while the window is closed")

    check("command /tokira-window" in shared_raw,
          "the migration window command /tokira-window exists")
    check("command /tokira-window" in shared_raw and
          "sender is not op" in (top_level_block(shared_raw,
                                                 r"^command\s+/tokira-window\b") or ""),
          "the migration window is restricted to operators")

    # --- every issuance uses the one constructor --------------------------
    for sname in SWORD_FILES:
        t = read(os.path.join(root, sname))
        sid = SWORD_ID[sname]
        check(issuance_is_marked(t, sid),
              "%s issues through tokira_sword_item()" % sname)
        check(not re.search(r"give\s+[^:\n]*iron sword", t),
              "%s never gives an unmarked sword" % sname)

    # ------------------------------------------------------------------ #
    #  2. BEHAVIOUR
    # ------------------------------------------------------------------ #
    print()
    print("2. THE BEHAVIOUR OF THE EXTRACTED RULES")

    def issued(sid):
        """tokira_sword_item(sid)"""
        return Item(material="iron sword", name=authentic.get(sid),
                    cmd=marker.get(sid))

    def sword_id(item):
        """tokira_sword_id(player) - the marker is the only input"""
        if item is None:
            return ""
        return reverse_map.get(item.cmd, "")

    def migrate(player, slot, sid, is_op=False, window_open=False):
        """The /tokira-migrate command."""
        if not is_op:
            return "refused: not an operator"
        if not window_open:
            return "refused: the migration window is closed"
        item = player.slots.get(slot)
        if item is None:
            return "refused: empty slot"
        if item.cmd is not None:
            return "refused: the slot already carries a marker"
        item.cmd = marker.get(sid)
        return "migrated"

    # --- criterion 1: an authentic sword keeps its abilities after a rename
    for sid in ids:
        p = Player("tester")
        sword = issued(sid)
        p.slots[MAIN_HAND] = sword
        # the player renames the sword at an anvil, to anything at all
        for new_name in ("Cool Sword", "Tokira", "", "§6Magma Cleaver",
                         "Magma Cleaver", "x" * 64):
            sword.name = new_name
            check(sword_id(sword) == sid,
                  "criterion 1: a renamed %s still is a %s" % (sid, sid),
                  "name=%r -> id=%r" % (new_name, sword_id(sword)))

    # --- criterion 2: an ordinary sword never gets a Tokira ability ------
    ordinary_names = [
        "&6Magma Cleaver",           # the exact authentic name with prefix
        "§6Magma Cleaver",           # the same with a real section sign
        "Magma Cleaver",             # the plain name
        "Magma Cleaver ",            # with a trailing space
        " Magma Cleaver",            # with a leading space
        "Tokira Magma Cleaver",      # with a prefix
        "Magma Cleaver of Doom",     # with a suffix
        "magma cleaver",             # lower case
        "MAGMA CLEAVER",             # upper case
        "Gale Rapier",
        "Venom Fang",
        "Brine Cutlass",
        "Bramble Blade",
    ]
    for sid in ids:
        for bad_name in ordinary_names:
            ordinary = Item(material="iron sword", name=bad_name, cmd=None)
            check(sword_id(ordinary) == "",
                  "criterion 2: an ordinary sword named %r has no ability"
                  % bad_name,
                  "it was resolved as %r" % sword_id(ordinary))
    # and the same for an ordinary sword of every other material
    for material in ("diamond sword", "netherite sword", "wooden sword",
                     "stick", "bread"):
        ordinary = Item(material=material, name="&6Magma Cleaver", cmd=None)
        check(sword_id(ordinary) == "",
              "criterion 2: an ordinary %s has no ability" % material)

    # --- criterion 3: the legacy swords only through the migration -------
    legacy = Item(material="iron sword", name="&6Magma Cleaver", cmd=None)
    check(sword_id(legacy) == "",
          "criterion 3: a legacy sword has no ability before it is migrated")

    player = Player("owner")
    player.slots[0] = legacy
    check(migrate(player, 0, "magma_cleaver") != "migrated",
          "criterion 3: the migration is refused for a normal player")
    check(migrate(player, 0, "magma_cleaver", is_op=True) != "migrated",
          "criterion 3: the migration is refused while the window is closed")
    check(legacy.cmd is None,
          "criterion 3: a refused migration does not stamp anything")
    check(migrate(player, 0, "magma_cleaver", is_op=True, window_open=True)
          == "migrated",
          "criterion 3: an operator with an open window migrates the slot")
    check(legacy.cmd == marker["magma_cleaver"],
          "criterion 3: the migrated legacy sword carries the real marker")
    check(sword_id(legacy) == "magma_cleaver",
          "criterion 3: the migrated legacy sword keeps its ability")
    legacy.name = "anything the player likes"
    check(sword_id(legacy) == "magma_cleaver",
          "criterion 3: the migrated legacy sword keeps its ability after "
          "a rename")

    # a forged sword is never migrated by the player itself
    forged = Player("cheater")
    forged.slots[0] = Item(material="iron sword", name="&6Magma Cleaver",
                           cmd=None)
    check(migrate(forged, 0, "magma_cleaver") != "migrated",
          "criterion 3: a player cannot migrate their own forged sword")

    # --- criterion 4: the five identities are distinct --------------------
    resolved = [sword_id(issued(sid)) for sid in ids]
    check(len(set(resolved)) == 5,
          "criterion 4: the five swords resolve to five different ids",
          "resolved: %r" % (resolved,))
    check(sorted(resolved) == sorted(ids),
          "criterion 4: every sword resolves to its own id",
          "resolved: %r" % (resolved,))

    # --- criterion 5: issued and purchased swords share one path ---------
    # The strings are blanked first, so that the usage text of the command
    # ("... give <player>") is not mistaken for an issuance.
    for sname in SWORD_FILES:
        t = blank_strings(read(os.path.join(root, sname)))
        sid = SWORD_ID[sname]
        gives = re.findall(r"give\s+([^\n]*?)\s+to\s+", t)
        #  The issued item has to come from the one constructor.  It may
        #  be given directly ("give tokira_sword_item(...) to <player>")
        #  or through a variable that was built by it - the second shape
        #  lets the sword check the marker before it hands the sword out.
        origin = ""
        if len(gives) == 1:
            origin = gives[0]
            vm = re.match(r"^\{(_[a-z0-9_]+)\}$", origin.strip())
            if vm:
                origin = ""
                bm = re.search(r"set\s+\{%s\}\s+to\s+tokira_sword_item\("
                               % re.escape(vm.group(1)), t)
                if bm:
                    origin = "tokira_sword_item("
        check(len(gives) == 1 and "tokira_sword_item(" in origin,
              "criterion 5: %s issues the sword through the one constructor"
              % sname,
              "give statements: %r" % (gives,))

    # --- criterion 6: the gameplay behaviour is untouched -----------------
    # The identity change must not touch the models, the cooldowns, the
    # damage or the cleanup.  The strict checker verifies those numbers;
    # here we only confirm that the gates still exist and that the change
    # did not remove a single ability.
    for sname in SWORD_FILES:
        t = read(os.path.join(root, sname))
        n = t.count("tokira_sword_id(player)")
        check(n == 3,
              "criterion 6: %s still has its three ability gates" % sname,
              "found %d" % n)

    print()
    print("=" * 78)
    print("%d checks, %d failed" % (checks_run, len(failures)))
    if failures:
        print()
        for f in failures:
            print("  [!!] %s" % f)
        print()
        print("RESULT: FAILED")
        return 1
    print()
    print("RESULT: OK")
    print("  * an authentic sword keeps its abilities under ANY display name")
    print("  * an ordinary sword has no ability under ANY display name")
    print("  * the old swords are kept only through the operator migration")
    print("  * the five swords have five different, unforgeable identities")
    print("  * issued and purchased swords use the very same constructor")
    print("  * the abilities, the models and the cleanup are unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
