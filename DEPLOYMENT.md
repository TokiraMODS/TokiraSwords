# Tokira Swords - Deployment & Live Verification

## 1. The script set

All five files belong together. They share **one global function registry**
(every plain `function` in Skript is global), so a partial deployment or a
partial reload breaks the whole set.

| File | Contents |
|---|---|
| `00_tokira_shared.sk` | the shared core library - 33 helpers (vector maths, VFX, display models, cutscene camera rig, damage, cleanup) **plus** `tokira_ult_gate()` and `tokira_sword_id()` |
| `01_magma_cleaver (2).sk` | Magma Cleaver (Common) - 29 part native block display rig |
| `02_gale_rapier (1).sk` | Gale Rapier (Common) - native item display blade |
| `03_venom_fang.sk` | Venom Fang (Common) - native item display blade, poison pools |
| `06_brine_cutlass.sk` | Brine Cutlass (Uncommon) - 29 part native block display rig |

### Why the shared library is its own file

Before this change the 33 shared helpers lived inside
`01_magma_cleaver (2).sk`. Two things went wrong with that:

* a syntax error anywhere in file 01 made Skript call
  `Functions.unregisterFunction()`, which removed the shared signatures and
  **invalidated the calls in files 02, 03 and 06** as well;
* the deployment implicitly depended on "file 01 has to be present".

Now no sword script provides a helper to another sword script, so the load
order of the five files does not matter at all.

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
2. disables stale or duplicate copies in the target directory with the leading
   `-` prefix,
3. copies all five files,
4. reloads **all** scripts (`skript reload`).

### 2.2 By hand

1. Copy all five `.sk` files into the Skript scripts folder.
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
   the functions of that file and invalidates the references the other four
   files hold - that is exactly how the original "magma_cmd is not defined"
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
| 1 | All five scripts load | console shows no Skript errors after `/skript reload` |
| 2 | Shift+F arms the ultimate | hold Shift, press F, action bar shows the ultimate name |
| 3 | Ultimate hits | let an enemy walk into the 5 s aura, the cutscene must start and the hit cooldown (45/45/50/55 s) must be applied |
| 4 | Ultimate whiffs | trigger it with nobody around, the miss cooldown (15 s) must be applied instead |
| 5 | Cooldowns | Magma 5/12/45/15, Gale 5/13/45/15, Venom 6/14/50/15, Brine 6/15/55/15 s - confirm with `/tokira status <player>` |
| 6 | Global ultimate lock | after a hit the lock blocks every ultimate for 30 s |
| 7 | Models | the 29 part Magma / Brine rig appears during the ability, the Gale / Venom blade appears as an item display; nothing is left behind afterwards |
| 8 | Damage | the victim dies with the attacker credited as the killer (`/damage` output / kill messages) |
| 9 | Cleanup | after an ability, a disconnect, a death and a reload no display entity with the metadata `tokira_model` is left (`/skript reload` and check for leftovers) |
| 10 | TPS | the server stays at the same TPS with the ability running; no per-tick entity scan (`/spark` or the Paper timings) |
| 11 | Magma angle | the overhead cleave starts at -140 deg and ends at +45 deg |

## 4. Troubleshooting

| Console message | Cause | Fix |
|---|---|---|
| `Function 'x' with parameters [...] is already registered in global` | an old copy of a script is still enabled next to the new set | disable it with the `-` prefix |
| `'x' is not a defined function` | a partial deploy or a partial reload | deploy all five files and run a full `/skript reload` |
| a script silently does nothing | the file failed to parse | check the console for the parse error of that file |
| the ultimate does not trigger | the player is not sneaking, the hotbar was swapped by another plugin, or a cooldown is still running | `/tokira status <player>` shows exactly which guard blocks it |

## 5. Why "on swap hand items" is the real Shift+F

In vanilla Minecraft **F is the swap-offhand key** and the server reports that
key press as `PlayerSwapHandItemsEvent`, which Skript exposes as
`on swap hand items`. `player is sneaking` is the Shift key being held, so
the two conditions together are the true, universal Shift+F input - identical
for all four swords.

Skript's newer `on input key press` event **cannot** be used for this: the
Bukkit `PlayerInputEvent` only carries the movement keys (forward, back, left,
right, jump, sneak, sprint). The F key is not part of the player input state
at all (see the `InputKey` enum in `org.skriptlang.skript.bukkit.input`).

`cancel event` stops the offhand from really being swapped, so Shift+F never
rearranges the hotbar.

All four swords run their ultimate through the shared `tokira_ult_gate()`
helper in `00_tokira_shared.sk`, so the guards (cutscene / running aura / 30 s
global lock / ultimate cooldown) are literally the same code for every sword.
