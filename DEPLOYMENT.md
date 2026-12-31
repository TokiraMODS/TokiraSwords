# Tokira Swords - Deployment & Live Verification

## 1. The script set

All seven files belong together. The six ability files share **one global
function registry** (every plain `function` in Skript is global), so a
partial deployment or a partial reload breaks that set.

`00_tokira_worldguard_guard.sk` and `07_bramble_blade.sk` are the exception:
their helpers are
**local functions** (`local function ...`), which live in the namespace of
their own script. They can never collide with a helper of another script,
so an old copy of the guard that is still on the server cannot break the
new one. The guard only borrows `tokira_sword_id()` from the shared
library.  The Bramble Blade uses local functions as well and it checks the
WorldGuard regions **itself** - it never depends on the separate guard.

| File | Contents |
|---|---|
| `00_tokira_shared.sk` | the shared core library - 38 helpers (vector maths, VFX, display models, block display rig primitives, cutscene camera rig, armour proof damage, cleanup) **plus** `tokira_ult_gate()` and `tokira_sword_id()` |
| `01_magma_cleaver (2).sk` | Magma Cleaver (Common) - 29 part native block display rig |
| `02_gale_rapier (1).sk` | Gale Rapier (Common) - 29 part native block display rig |
| `03_venom_fang.sk` | Venom Fang (Common) - 29 part native block display rig, poison pools |
| `06_brine_cutlass.sk` | Brine Cutlass (Uncommon) - 29 part native block display rig |
| `07_bramble_blade.sk` | Bramble Blade (Uncommon) - 29 part native block display rig, its **own** WorldGuard check (needs WorldGuard) |
| `00_tokira_worldguard_guard.sk` | WorldGuard guard - switches the three abilities off inside every WorldGuard region (needs WorldGuard) |

### Why the shared library is its own file

Before this change the 33 shared helpers lived inside
`01_magma_cleaver (2).sk`. Two things went wrong with that:

* a syntax error anywhere in file 01 made Skript call
  `Functions.unregisterFunction()`, which removed the shared signatures and
  **invalidated the calls in files 02, 03, 06 and 07** as well;
* the deployment implicitly depended on "file 01 has to be present".

Now no sword script provides a helper to another sword script, so the load
order of the seven files does not matter at all.

> **Load order is safe.** Upstream Skript runs `preLoad()` (which registers the
> function *signatures*) for every structure of every script before it runs
> `load()` (which parses the *bodies*). A call therefore always finds its
> signature, no matter which file is parsed first
> (`ScriptLoader#loadStructures`).

## 2. Deploying

### 2.1 Automated

```bash
# dry run - shows what would happen, changes nothing
python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts --dry-run

# deploy + full reload through RCON
python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts \
    --rcon-host 127.0.0.1 --rcon-port 25575 --rcon-password 'secret'

# deploy without reloading (reload by hand afterwards)
python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts --no-reload
```

The tool

1. runs the checker in strict mode and aborts if the source set is broken,
2. runs the behavioural verification of the sword identity and the
   structural lint of the scripts, and aborts if either fails,
3. disables stale or duplicate copies in the target directory with the leading
   `-` prefix (this is what removes an old `08_tokira_worldguard_guard.sk`
   after the guard moved to `00_`),
4. copies all seven files,
5. reloads **all** scripts (`skript reload`).

The three local checks can also be run on their own:

```bash
python3 tools/check_skript_functions.py --strict   # namespaces + gameplay + anti forgery
python3 tools/verify_sword_identity.py              # the behaviour of the identity rules
python3 tools/lint_skript_structure.py              # the shape of the scripts
```

### 2.2 By hand

#### The order that matters

1. **Delete the old files on the server first.** Every file of the set has
   to be replaced, and a file manager that finds an existing name often
   renames the NEW file to `07_bramble_blade (1).sk` - then the server
   loads the OLD file and the NEW one side by side, and the old one wins.
   That is how a fresh upload ends up still serving the old script.
2. Upload the files with **exactly** these names (the `(1)` / `(2)` in the
   names of two of them belong to the file names, not to a copy):

   ```
   00_tokira_shared.sk
   00_tokira_worldguard_guard.sk
   01_magma_cleaver (2).sk
   02_gale_rapier (1).sk
   03_venom_fang.sk
   06_brine_cutlass.sk
   07_bramble_blade.sk
   ```

3. `/skript reload` - a **full** reload, not a single script reload.

#### The console tells you what is live

Every file of the set prints its **bundle id** when it loads, so the
console shows exactly which version of which file the server runs:

```
[Tokira] 00_tokira_shared.sk loaded (bundle 2026-12-26-c) - 5 swords: magma 91001, gale 91002, venom 91003, brine 91004, bramble 91005
[Tokira] 00_tokira_worldguard_guard.sk loaded (bundle 2026-12-26-c). /tokiraguard <player> shows what it sees.
[Tokira] 01_magma_cleaver (2).sk loaded (bundle 2026-12-26-c).
[Tokira] 02_gale_rapier (1).sk loaded (bundle 2026-12-26-c).
[Tokira] 03_venom_fang.sk loaded (bundle 2026-12-26-c).
[Tokira] 06_brine_cutlass.sk loaded (bundle 2026-12-26-c).
[Tokira] 07_bramble_blade.sk loaded (bundle 2026-12-26-c) - marker 91005.
```

* A **missing line** means that file is not loaded (it failed to parse, or
  it was never uploaded - or it is still the old version, which does not
  print a line yet).
* Two **different** bundle ids mean a half uploaded set.
* The bundle id is changed in **all seven files** whenever one of them
  changes, and the checker refuses a set that carries more than one id.

#### What is really running?

`/tokirastatus` (operators only) prints the state of the seven files:

```
=== TOKIRA FILES ===
00_tokira_shared.sk            | loaded (bundle 2026-12-26-c)
00_tokira_worldguard_guard.sk  | loaded (bundle 2026-12-26-c)
01_magma_cleaver (2).sk        | loaded (bundle 2026-12-26-c)
02_gale_rapier (1).sk          | loaded (bundle 2026-12-26-c)
03_venom_fang.sk               | loaded (bundle 2026-12-26-c)
06_brine_cutlass.sk            | loaded (bundle 2026-12-26-c)
07_bramble_blade.sk            | loaded (bundle 2026-12-26-c)
The shared core knows:
  magma_cleaver (marker 91001)
  gale_rapier (marker 91002)
  venom_fang (marker 91003)
  brine_cutlass (marker 91004)
  bramble_blade (marker 91005)
```

* `NOT REPORTED` means that file did not register itself: it is the
  **old** version (it does not report itself yet), it was never uploaded,
  or it failed to parse.
* `bramble_blade (missing)` means the shared core does not know the
  Bramble Blade - that is the plain iron sword.

#### Only the Bramble Blade is broken?

Then only **two** files have to be replaced - the shared core and the
Bramble Blade:

```
00_tokira_shared.sk
07_bramble_blade.sk
```

* The shared core owns the marker table, so it is the file that has to
  know the new sword. Without it the sword comes out as a plain iron
  sword.
* The Bramble Blade brings the parse fixes, the marker check of the give
  command and the report of the live files.
* The other five files are **not** needed for the Bramble: the shared
  core did not change a single helper, so the older versions of the other
  five keep working with it. They are only one reporting line behind -
  until they are uploaded as well, `/tokirastatus` shows them as
  `NOT REPORTED`.


You upload **exactly seven files** - the seven `.sk` scripts. The `tools/`
folder, the README and the ability reference stay on your machine; the
server never needs them.

| Upload to the server | Stays local |
|---|---|
| `00_tokira_shared.sk` | `tools/check_skript_functions.py` |
| `01_magma_cleaver (2).sk` | `tools/verify_sword_identity.py` |
| `02_gale_rapier (1).sk` | `tools/lint_skript_structure.py` |
| `03_venom_fang.sk` | `tools/deploy_tokira.py` |
| `06_brine_cutlass.sk` | `README.md`, `DEPLOYMENT.md` |
| `07_bramble_blade.sk` | |
| `00_tokira_worldguard_guard.sk` | |
| | `custom_swords_abilities_and_cooldowns-v2.txt` |

Server side you need **Skript 2.12+** and **SkBee**. Nothing else -
DisplayEntityUtils and PacketEvents are not used any more.

`00_tokira_worldguard_guard.sk` and `07_bramble_blade.sk` additionally need
**WorldGuard**. They use Skript's WorldGuard hook (`regions at
<location>`) and therefore only load when WorldGuard is installed. Without
WorldGuard those two files do not parse; the five other files are
unaffected.

> **The `00_` prefix is not decoration.** Skript loads the scripts of a
> folder in the alphabetical order of their file names and registers the
> handlers of an event in that order. Inside one event priority the
> handler that was registered first runs first. The guard therefore has to
> load **before** the four sword files, otherwise an ability handler could
> run before the guard and start the ability before it is blocked. Keep the
> name as it is.
>
> **No server config has to be changed.** The guard does not rely on
> the event priority to block the abilities: it *mutes* the player, and
> the shared gate `tokira_sword_id(player) is "<sword id>"` of every
> ability then fails. The ability is blocked by its own condition, so the
> `plugin priority` of `plugins/Skript/config.yml` does not matter.
>
> **Always reload the whole set, never a single file.** The six ability
> scripts share one global function registry, so a partial reload breaks
> that set. The guard is the exception - it only uses local functions and
> the shared library - but reload the whole set anyway, it is the same
> command.

1. Copy all seven `.sk` files into the Skript scripts folder.
2. Disable stale or duplicate copies by **renaming** them with a leading `-`
   (for example `-01_magma_cleaver (2).sk`). Skript ignores every file whose
   name starts with `-` (`ScriptLoader.DISABLED_SCRIPT_PREFIX`), and the old
   version stays on disk so it can be re-enabled.
   *Never* leave an old copy of file 01 next to `00_tokira_shared.sk` - both
   declare the same global helpers and Skript rejects the second one with
   `Function 'magma_forward' with parameters [...] is already registered in
   global`.
3. Reload the **whole** script set in the server console:

   ```
   /skript reload
   ```

   Do **not** use `/skript reload <file>`. Reloading a single file unregisters
   the functions of that file and invalidates the references the other files
   hold - that is exactly how the original "magma_cmd is not defined"
   failure was produced.

4. Watch the console. There must be **no** red error lines and **no**
   `... is not a defined function` / `... is already registered in global`.

## 3. Live verification checklist

`/tokira status <player>` (added in `00_tokira_shared.sk`) prints the live
state of a player: held sword, sneaking flag, all three cooldowns, the global
ultimate lock, the cutscene flag, the aura flag and whether Shift+F would
currently be accepted. Use it to verify the ultimate path.

| # | Check | How |
|---|---|---|
| 1 | All seven scripts load | console shows no Skript errors after `/skript reload` |
| 1a | The console names the swords | the reload prints `[Tokira] shared core loaded - 5 swords: magma 91001, gale 91002, venom 91003, brine 91004, bramble 91005` and `[Tokira] Bramble Blade loaded - marker 91005.` |
| 1b | The issued sword carries its marker | `/brambleblade give <player>` prints "marker 91005"; `/tokira status <player>` shows the same marker. If the command refuses instead, `00_tokira_shared.sk` on the server is too old |
| 1c | The shop sells working swords | `/tokirashop <price>`, buy one sword, then `/tokira inspect <buyer>`: the sword must show `tokira (bramble_blade, marker 91005)` and not `no marker` |
| 2 | Shift+F arms the ultimate | hold Shift, press F, action bar shows the ultimate name |
| 3 | Ultimate hits | let an enemy walk into the 5 s aura, the cutscene must start and the hit cooldown (45/45/50/55/60 s) must be applied |
| 4 | Ultimate whiffs | trigger it with nobody around, the miss cooldown (15 s) must be applied instead |
| 5 | Cooldowns | Magma 5/12/45/15, Gale 5/13/45/15, Venom 6/14/50/15, Brine 6/15/55/15, Bramble 7/16/60/15 s - confirm with `/tokira status <player>` |
| 6 | Global ultimate lock | after a hit the lock blocks every ultimate for 30 s |
| 7 | Models | the 29 part rig of the sword appears during the ability; nothing is left behind afterwards |
| 8 | Damage | the victim dies with the attacker credited as the killer (`/damage` output / kill messages) |
| 8a | Armour proof damage | hit an armoured dummy (full diamond) and an unarmoured one: the hit must remove the **same** number of hearts in both cases (Magma primary = 12 hearts, Gale ultimate = 24 hearts, Venom ultimate = 20 hearts, Brine ultimate = 20 hearts, Bramble ultimate = 20 hearts) |
| 9 | Cleanup | after an ability, a disconnect, a death and a reload no display entity with the metadata `tokira_model` is left (`/skript reload` and check for leftovers) |
| 10 | TPS | the server stays at the same TPS with the ability running; no per-tick entity scan (`/spark` or the Paper timings) |
| 11 | Magma angle | the overhead cleave starts at -140 deg and ends at +45 deg |
| 12 | Rename proof | rename an authentic sword at an anvil (any name): all three abilities must keep working |
| 13 | No forged powers | rename an ordinary sword to `Magma Cleaver`: it must keep **no** ability at all |
| 13a | No forged powers with the prefix | rename an ordinary sword to `&6Magma Cleaver` (the authentic name with its colour prefix, typed with a real `&` or `§`): it must keep **no** ability at all |
| 13b | No forged powers inside a name | rename an ordinary sword to `Tokira Magma Cleaver` or `Magma Cleaver of Doom`: it must keep **no** ability at all |
| 14 | Legacy migration | `/tokira-window open`, then `/tokira inspect <player>`, then `/tokira-migrate <player> magma_cleaver <slot>`: the sword in that slot keeps its three abilities after the command, and `/tokira-window close` reports the audit |
| 14a | The migration is not forgeable | `/tokira-migrate <player> magma_cleaver <slot>` while the window is closed: the command must be refused and the item must stay unmarked |
| 15 | No abilities in a WorldGuard region | stand inside a WorldGuard region with an authentic sword: Shift + Left-Click, Shift + Right-Click and Shift + F must all do nothing (the action bar shows "The sword abilities are off in this area.") |
| 15a | The guard does not leak | leave the region: all three abilities must work again |
| 15b | The guard does not block ordinary items | inside the region, a normal attack and a normal item use must still work |
| 15c | The guard does not touch forged swords | inside the region, an ordinary (renamed) sword must stay powerless anyway |
| 15d | The guard really fires | the console writes `[Tokira] blocked an ability of <player> at <position>` every time an ability is blocked |
| 15e | The report | `/tokiraguard <player>` prints the WorldGuard regions at that position, the sword in the main hand and the verdict (`BLOCKED` / `would WORK`) |
| 15f | Mute flag | `/tokiraguard <player>` inside the region shows `mute flag: true` and the console writes `[Tokira] blocked an ability of ...` when the ability is used |
| 15g | No race | the ability does not start even if the guard's click handler runs **after** the ability handler - the mute flag blocks the ability on its own, so the event priority does not matter |
| 15h | The Bramble Blade guards itself | with the Bramble Blade in the hand, stand inside a WorldGuard region: all three abilities must do nothing **even when `00_tokira_worldguard_guard.sk` is not deployed at all** |
| 15i | The Bramble root | hit an enemy with Thornbind Vines: the enemy must not be able to walk for 2 seconds and must be able to move again afterwards |
| 15j | The Bramble dome is temporary | the dome of Overgrowth Dome must disappear after 8 seconds and it must not replace a block that was not air |
| 15k | The Bramble tree is cleaned up | after the Strangling Overgrowth cutscene no display entity with the metadata `tokira_model` may be left behind |

### The sword marker

The five swords are identified by a hidden `custom_model_data` marker, not by
their display name:

| Marker | Sword |
|---|---|
| `91001` | Magma Cleaver |
| `91002` | Gale Rapier |
| `91003` | Venom Fang |
| `91004` | Brine Cutlass |
| `91005` | Bramble Blade |

`tokira_sword_item("<id>")` in `00_tokira_shared.sk` is the single issuance
path - every sword that is handed out must come from it (that includes a shop
or a reward). A sword that was issued **before** the marker existed was a
plain `iron sword named ...` item, so its display name is the only thing
that told it apart from an ordinary sword - and a display name is player
controlled, so it cannot be used as evidence. Those swords are therefore
migrated by an operator, one slot at a time (see below).

### The shop has to sell the marked swords

A shop entry that holds a plain `iron sword named "&6Magma Cleaver"` sells a
sword **without the marker**. The buyer gets an item that looks right and
does nothing - the display name is not evidence, only the marker is.

`/tokirashop <price>` (operators only) installs the **five** swords as shop
entries of the EasyShop, straight from `tokira_sword_item()`, so every sword
the shop sells carries the same unforgeable marker as every sword that is
given with `/brambleblade give` and friends. The command prints the id of
every new entry; the old preset entries are removed with
`/easyshop remove <id>`.

The EasyShop of this server stores its entries in these variables, which
the command writes:

| Variable | Meaning |
|---|---|
| `{easyshop::entry::<id>::item}` | the item of the entry |
| `{easyshop::entry::<id>::price}` | the buy price |
| `{easyshop::entry::<id>::amount}` | how many are given per purchase |
| `{easyshop::entry::<id>::sell}` | the sell price (`0` = the sell rate) |
| `{easyshop::ids::*}` | the entry ids, in display order |
| `{easyshop::nextid}` | the next free entry id |

### Migrating the swords that were issued before the marker

There is **no** automatic migration: a name comparison would let a player
forge a sword simply by typing the authentic name at an anvil. The
migration is a controlled, audited, operator driven operation:

| Step | Command | Notes |
|---|---|---|
| 1 | `/tokira-window open` | operators and console only; the window has to be open for a migration to run |
| 2 | `/tokira inspect <player>` | prints every slot of the player with the display name and the marker |
| 3 | `/tokira-migrate <player> <sword id> <slot>` | stamps the marker into that one slot |
| 4 | `/tokira-window close` | closes the window and prints the number of migrations |

* The sword id is `magma_cleaver`, `gale_rapier`, `venom_fang`,
  `brine_cutlass` or `bramble_blade`.
* The slot number is the one from the inspect report: `0-8` hotbar, `9-35`
  inventory, `36-39` armour, `40` off hand, `41` main hand.
* The migration refuses an empty slot, a slot that already carries a marker
  and a slot that does not hold a sword.
* Every migration is appended to the audit log `{tokira.migration.log}`;
  `/tokira-window status` prints it.
* An item that cannot be certified is simply reissued:
  `/magmacleaver give <player>` (and its four sisters). A reissued sword
  carries the very same marker as a migrated one.

## 4. Troubleshooting

| Console message | Cause | Fix |
|---|---|---|
| `Function 'x' with parameters [...] is already registered in global` | an old copy of a script is still enabled next to the new set | disable it with the `-` prefix |
| `'x' is not a defined function` | a partial deploy or a partial reload | deploy all seven files and run a full `/skript reload` |
| a script silently does nothing | the file failed to parse | check the console for the parse error of that file |
| the ultimate does not trigger | the player is not sneaking, the hotbar was swapped by another plugin, or a cooldown is still running | `/tokira status <player>` shows exactly which guard blocks it |
| the script set does not load at all and the console mentions a damage source | the server runs Skript older than 2.12 - the custom damage source syntax needs Skript 2.12 and Paper 1.20.4+ | check `/skript version`, update Skript, then reload the whole set |
| the abilities hit but the damage looks far too low | the damage went through `make <attacker> damage <victim> ...` instead of `magma_hurt()` - that path uses the vanilla `minecraft:player_attack` type, which armour reduces | use `magma_hurt(<victim>, <hearts>, <attacker>)` for every hit |
| display entities are left behind after a cutscene | the cutscene props were never registered for cleanup | every ultimate calls `mc_props_set({_id}, {_props::*})` right after it creates the camera, the puppets and the sword rig |
| `Can't understand this condition/effect: apply slowness 255 to {_v} for {_seconds} seconds` | a time unit cannot follow a **variable** - `5 seconds` is a timespan, but `{_seconds} seconds` is not | carry the duration in a **timespan** variable (`t: timespan` + `for {_t}`), or write the literal |
| `Can't understand this loop: 'while {_x} <= {_r}'` | Skript has **no** `loop while` | use a counted loop (`loop 7 times:`) and compute the range by hand |
| `There are multiple loops that match loop-value` | two loops are open at the same place, so the plain `loop-value` is ambiguous | use `loop-value-2` / `loop-value-3` (the index counts the open loops) |
| the sword comes as a **plain iron sword** (no name, no abilities) | `00_tokira_shared.sk` on the server is **older** than the sword: it has no branch for that sword, so `tokira_sword_item()` answers with a plain `iron sword` | re-upload **all seven** files and run a full `/skript reload` - the Bramble Blade now refuses to hand out an unmarked sword and says exactly this on the console |
| the sword has the right name but **no abilities** | the item carries no marker, so the server does not trust it | `/tokira inspect <player>` shows the marker of every slot (`no marker` = the item is not authentic) |
| a **bought** sword has no abilities | the shop entry holds a plain `iron sword named ...` - the display name is not evidence | install the marked swords with `/tokirashop <price>` and remove the old entries with `/easyshop remove <id>` |

## 5. Why "on swap hand items" is the real Shift+F

In vanilla Minecraft **F is the swap-offhand key** and the server reports that
key press as `PlayerSwapHandItemsEvent`, which Skript exposes as
`on swap hand items`. `player is sneaking` is the Shift key being held, so
the two conditions together are the true, universal Shift+F input - identical
for every sword of the set.

Skript's newer `on input key press` event **cannot** be used for this: the
Bukkit `PlayerInputEvent` only carries the movement keys (forward, back, left,
right, jump, sneak, sprint). The F key is not part of the player input state
at all (see the `InputKey` enum in `org.skriptlang.skript.bukkit.input`).

`cancel event` stops the offhand from really being swapped, so Shift+F never
rearranges the hotbar.

Every sword runs its ultimate through the shared `tokira_ult_gate()`
helper in `00_tokira_shared.sk`, so the guards (cutscene / running aura / 30 s
global lock / ultimate cooldown) are literally the same code for every sword.

## 6. Damage and armour

Every hit goes through `magma_hurt()` in `00_tokira_shared.sk`:

```skript
set {_src} to a custom damage source:
    set the damage type to minecraft:generic
    set the causing entity to {_p}
    set the direct entity to {_p}
    set the damage location to location of {_v}
damage {_v} by {_amount} hearts using {_src}
```

`minecraft:generic` is in the vanilla `#minecraft:bypasses_armor` tag, so the
raw amount lands on the target no matter how much armour it wears, while the
causing and direct entity keep the attacker visible in the kill credit, the
death message and the mob kill statistics.

`make <attacker> damage <victim> by <n> hearts` must not be used for the
abilities: Paper resolves that to the vanilla `minecraft:player_attack` damage
type, which is **not** armour bypassing, so a full diamond set reduces every
ability hit by 80%.

This needs **Skript 2.12+** (custom damage source syntax) and **Paper
1.20.4+** (`org.bukkit.damage.DamageSource`).
