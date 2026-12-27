# TokiraSwords

Skript ability scripts for the four Tokira swords on a Paper 26.3 server
(Skript 2.10+, SkBee, PacketEvents, DisplayEntityUtils).

| File | Sword | Tier | Model | Cooldowns (primary / secondary / ultimate hit / ultimate miss) |
|---|---|---|---|---|
| `00_tokira_shared.sk` | *shared core library* | - | - | - |
| `01_magma_cleaver (2).sk` | Magma Cleaver | Common | 29 native block displays | 5 / 12 / 45 / 15 s |
| `02_gale_rapier (1).sk` | Gale Rapier | Common | native item display | 5 / 13 / 45 / 15 s |
| `03_venom_fang.sk` | Venom Fang | Common | native item display | 6 / 14 / 50 / 15 s |
| `06_brine_cutlass.sk` | Brine Cutlass | Uncommon | 29 native block displays | 6 / 15 / 55 / 15 s |

## Controls

* **Shift + Left-Click** - primary ability
* **Shift + Right-Click** - secondary ability
* **Shift + F** - ultimate (5 s contact aura, then a cutscene on hit)

## The five files are one unit

Every plain `function` in Skript is registered in the **global** namespace, so
all five files share one function registry. Deploy them together and reload
the **whole** script set (`/skript reload`) - never a single file. See
[DEPLOYMENT.md](DEPLOYMENT.md) for the full procedure, the live verification
checklist and the troubleshooting table.

The shared helpers live in `00_tokira_shared.sk` so that no sword script
provides a helper to another sword script. Filename order does not matter:
upstream Skript registers every function signature (`preLoad()`) before it
parses any body (`load()`).

## Tools

```bash
# namespace aware cross-file function checker (+ strict gameplay invariants)
python3 tools/check_skript_functions.py --strict

# deploy the complete set and reload it as a whole
python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts --dry-run
```

`/tokira status <player>` prints the live state of a player (held sword,
sneaking flag, cooldowns, locks, and whether Shift+F would be accepted).
