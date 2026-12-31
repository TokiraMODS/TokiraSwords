# TokiraSwords

Skript ability scripts for the five Tokira swords on a Paper 26.3 server
(**Skript 2.12+** and **SkBee** - that is all; the models are native block
displays and the cutscene camera is a native item display, so
DisplayEntityUtils and PacketEvents are not needed).

| File | Sword | Tier | Model | Cooldowns (primary / secondary / ultimate hit / ultimate miss) |
|---|---|---|---|---|
| `00_tokira_shared.sk` | *shared core library* | - | - | - |
| `01_magma_cleaver (2).sk` | Magma Cleaver | Common | 29 native block displays | 5 / 12 / 45 / 15 s |
| `02_gale_rapier (1).sk` | Gale Rapier | Common | 29 native block displays | 5 / 13 / 45 / 15 s |
| `03_venom_fang.sk` | Venom Fang | Common | 29 native block displays | 6 / 14 / 50 / 15 s |
| `06_brine_cutlass.sk` | Brine Cutlass | Uncommon | 29 native block displays | 6 / 15 / 55 / 15 s |
| `07_bramble_blade.sk` | Bramble Blade | Uncommon | 29 native block displays | 7 / 16 / 60 / 15 s |

Every sword shows a **real 3D model** while its ability runs: a rig of native
block displays that is built, posed, moved and removed with native display
expressions only - no `/summon`, no `/item` command spam, no entity selector
scan. There is no floating sword while a weapon is merely equipped.

## Controls

* **Shift + Left-Click** - primary ability
* **Shift + Right-Click** - secondary ability
* **Shift + F** - ultimate (5 s contact aura, then a cutscene on hit)

## The Bramble Blade (Uncommon)

`07_bramble_blade.sk` is the fifth sword of the set and the first one that
carries **its own WorldGuard check**.

| Input | Ability | What happens |
|---|---|---|
| Shift + Left-Click | **Thornbind Vines** (7 s) | Thorny vines (`HAPPY_VILLAGER` + dark green `DUST`) shoot out of the blade and root everything they touch for 2 seconds. The blade is raised and driven into the ground (DEU: left palm ground slap). |
| Shift + Right-Click | **Overgrowth Dome** (16 s) | A temporary dome of leaf blocks and cobwebs sprouts ring by ring around the target and holds it in place. The dome is removed again after 8 seconds and never touches a block that was not air. The blade is raised straight up (DEU: two handed vertical sword raise). |
| Shift + F | **Strangling Overgrowth** (60 s hit / 15 s whiff) | A 5 second petal-and-vine aura. On contact the camera pans upward while a giant thorny tree erupts out of the ground beneath the victim and blooms into spores. |

* The **root** is not a vanilla effect: it is Slowness 255 plus a per tick
  reset of the horizontal velocity, so the victim can neither walk away nor
  be pushed away. It ends by itself.
* The **dome** is built out of real blocks, but only where the block is
  air, and every block is remembered, so the dome is temporary and it never
  destroys a build.
* The **tree** of the ultimate is made of native block displays, so it is
  removed with the cutscene even when the cutscene is interrupted.

## Sword identity (rename proof)

The abilities used to be tied to the **display name** of the held item
(`name of player's tool contains "Magma Cleaver"`). A display name is
cosmetic and the player can change it at any anvil, so that was wrong in
both directions: renaming an authentic sword *removed* its abilities and
renaming an ordinary sword to `Magma Cleaver` *added* them.

Every authentic sword now carries a **stable marker** in its
`custom_model_data` (the hidden `custom_model_data` item component):

| Marker | Sword |
|---|---|
| `91001` | Magma Cleaver |
| `91002` | Gale Rapier |
| `91003` | Venom Fang |
| `91004` | Brine Cutlass |
| `91005` | Bramble Blade |

* The marker is invisible, it survives an anvil rename, and a player can
  never set it - so an ordinary sword can never become a Tokira sword.
* `tokira_sword_id(player)` in `00_tokira_shared.sk` is the **only** place
  that decides which sword a player holds; all fifteen ability gates use it.
  It reads the marker and nothing else - not the display name, not the lore,
  not the repair cost.
* Swords are handed out through `tokira_sword_item("<id>")`, the single
  issuance path. Any new shop or reward that hands out a Tokira sword must
  use that helper as well, so the sword carries the very same marker.
* `/tokirashop <price>` installs the five marked swords as entries of the
  EasyShop, so the shop never sells a sword without a marker (a display
  name alone is not evidence - a bought sword would have no abilities).
* The Bramble Blade checks the marker of the item **before** it hands it
  out. If the shared core on the server is older than the sword, the
  command refuses and names the file to re-upload instead of silently
  handing out a plain iron sword.
* **A display name never decides anything.** A name is player controlled -
  an anvil writes any name a player likes - so the scripts never compare a
  name with anything. A name is only ever *written* (when a sword is
  issued) and only ever *printed* (in the operator report `/tokira
  inspect`). `tools/check_skript_functions.py --strict` fails the build if
  a name comparison ever comes back.
* **Existing swords are kept by a controlled migration.** The swords that
  were issued before the marker existed were plain `iron sword named ...`
  items, so their display name is the only thing that tells them apart from
  an ordinary sword - and a player controlled name cannot be used as
  evidence. They are therefore migrated by an operator, who looks at the
  inventory and states the slot and the sword:

  | Command | What it does |
  |---|---|
  | `/tokira-window open` | opens the migration window (operators only) |
  | `/tokira inspect <player>` | lists every slot of the player with its marker |
  | `/tokira-migrate <player> <sword id> <slot>` | stamps the marker into that one slot |
  | `/tokira-window close` | closes the window and prints the audit summary |

  The migration never looks at the display name: it works on a slot number
  and a sword id that the **operator** states, and the server writes the
  unforgeable marker into that exact item. A player can neither open the
  window nor pick a slot, so a renamed ordinary sword can never be
  certified. Every migration is written to the audit log
  `{tokira.migration.log}`.

  If an item cannot be certified, the sword is simply reissued with
  `/magmacleaver give <player>` (and its four sisters) - that path writes
  the very same marker, so a reissued sword is indistinguishable from a
  migrated one.

## No abilities inside WorldGuard regions

`00_tokira_worldguard_guard.sk` switches the three abilities off while a
player stands inside a WorldGuard region. It is a **separate file** - the
four older ability scripts are not touched at all.

The **Bramble Blade** (`07_bramble_blade.sk`) is the exception: it carries
its **own** WorldGuard check inside its own script. The local function
`bramble_in_region()` asks Skript's WorldGuard hook (`regions at location
of <player>`) and all three abilities refuse to run inside a region. The
separate guard stays unchanged for the four older swords, and while it
happens to be loaded it blocks the Bramble Blade as well - the protection
only ever gets stronger, but the Bramble Blade never depends on it.

There is nothing to set up: every WorldGuard region is a guarded area, and
**no server config has to be changed**.

### How it blocks

All twelve abilities of the four older swords start with the same two
conditions:

```
player is sneaking
tokira_sword_id(player) is "magma_cleaver"
```

`tokira_sword_id()` is a function of the shared library. The guard can
**mute** a player, and a muted player makes `tokira_sword_id()` answer
`""`. The gate above then fails and the ability does not start.

That is the whole trick: **the ability is blocked by its own condition and
not by a cancelled event.** So it does not matter

* which of the two handlers runs first,
* whether one file or the whole set is reloaded,
* which `plugin priority` the Skript config uses.

The guard keeps the mute flag up to date:

```
every 1 tick     the players that are sneaking or already muted
every 1 second   every online player
on player move   the players that are sneaking or already muted
on click         the player of the click
```

A player has to *move* into a region, so the flag is correct long before
the next click arrives.

The click handlers cancel the click as well (with the **lowest** event
priority, so the sword is not used at all inside a region) and they write
the proof into the console. Cancelling is the nice-to-have; the mute flag
is what actually blocks the ability.

The guard mirrors the preconditions of the abilities (sneaking, holding a
real marker backed Tokira sword), so it never touches anything else:

* only the abilities are blocked - a normal attack, a normal item use and
  the rest of the game keep working as before;
* an ordinary sword or a renamed copy is not affected, because it has no
  ability to block in the first place.

The file needs WorldGuard, because the region list comes from Skript's
WorldGuard hook (`regions at <location>`).

If the guard script is gone, `{tokira.guard.active}` is not set and the
shared library ignores the flags - the swords simply work again.

### Checking the guard

```
/tokiraguard <player>      a report: regions, sword, position, verdict
/tokiraguard <player> off  switch the guard off
/tokiraguard <player> on   switch the guard on again
```

The report shows the **mute flag** - that is the value the abilities
really use:

```
mute flag: true  - the abilities are BLOCKED here
mute flag: false - the abilities would WORK here
```

Every time the guard blocks an ability it writes one line into the console
(`[Tokira] blocked an ability of ...`), at most every 10 seconds per
player. If that line never appears, the guard never fired.

## Damage

All damage goes through the shared helper `magma_hurt()` in
`00_tokira_shared.sk`. It builds an **explicit damage source** whose damage
type is `minecraft:generic` and whose causing *and* direct entity are the
attacker:

* `minecraft:generic` is part of the vanilla `#minecraft:bypasses_armor` tag,
  so **armour no longer reduces the hit**;
* the attacker stays the causing/direct entity, so kill credit, the death
  message, mob-kill statistics and anti-cheat still see the real attacker.

`make <attacker> damage <victim> by <n> hearts` must **not** be used: Paper
turns that into the vanilla `minecraft:player_attack` damage type, which is
*not* armour bypassing - a full diamond set (20 armour points = 80% reduction)
used to cut every ability down to a fifth.

| Sword | Primary | Secondary | Ultimate |
|---|---|---|---|
| Magma Cleaver | 12 hearts | 10 hearts | 24 hearts |
| Gale Rapier | 5 / 8 / 11 hearts (three thrusts) | 10 hearts | 24 hearts |
| Venom Fang | 12 hearts | 10 hearts | 20 hearts |
| Brine Cutlass | 8 hearts | 9 hearts | 20 hearts |
| Bramble Blade | 8 hearts | 9 hearts | 20 hearts |

One heart is two hit points, so the Magma Cleaver's primary hit removes 24 HP
from an unarmoured target and exactly the same 24 HP from a target in full
diamond armour.

## The seven files are one unit

Every plain `function` in Skript is registered in the **global** namespace, so
all seven files share one function registry. Deploy them together and reload
the **whole** script set (`/skript reload`) - never a single file. See
[DEPLOYMENT.md](DEPLOYMENT.md) for the full procedure, the live verification
checklist and the troubleshooting table.

The shared helpers live in `00_tokira_shared.sk` so that no sword script
provides a helper to another sword script. Filename order does not matter:
upstream Skript registers every function signature (`preLoad()`) before it
parses any body (`load()`).

## Minimum server version

The armour proof damage uses Skript's *custom damage source* syntax, which
was added in **Skript 2.12** and needs `org.bukkit.damage.DamageSource`
(Paper 1.20.4+). On an older Skript the shared core would not load at all -
check `/skript version` before deploying.

## Tools

```bash
# namespace aware cross-file function checker (+ strict gameplay invariants)
python3 tools/check_skript_functions.py --strict

# deploy the complete set and reload it as a whole
python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts --dry-run
```

`/tokira status <player>` prints the live state of a player (held sword,
sneaking flag, cooldowns, locks, and whether Shift+F would be accepted).

## Golden apple hearts

A golden apple does not add hearts to the health bar - it grants the
`Absorption` potion effect, and those hearts soak the first four hearts of
every hit. Every Tokira hit therefore removes the `Absorption` effect of its
victim **before** the damage is applied (`magma_absorb` in the shared core),
so the golden apple hearts are gone and the hit lands on the real health.

## Diagnostics

`/set {mc.debug} to true` switches on an action bar message for every single
hit of every sword, so it is obvious whether an ability reached its target at
all. `{mc.hits}` counts every hit that was actually dealt.
`/set {mc.debug} to false` switches it off again.
