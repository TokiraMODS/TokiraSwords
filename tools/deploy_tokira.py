#!/usr/bin/env python3
"""
deploy_tokira.py - deploy the complete Tokira Sword script set and reload it
as a whole.

The set is seven files that have to live on the server TOGETHER:

    00_tokira_shared.sk        the shared core library (52 helpers)
    01_magma_cleaver (2).sk    Magma Cleaver
    02_gale_rapier (1).sk      Gale Rapier
    03_venom_fang.sk           Venom Fang
    00_tokira_worldguard_guard.sk  WorldGuard guard (blocks the abilities)
    06_brine_cutlass.sk        Brine Cutlass
    07_bramble_blade.sk        Bramble Blade (its own WorldGuard check)

Why "together" matters: Skript registers a plain `function` in the GLOBAL
namespace, so all seven files share one function registry.  Reloading only a
part of the set unregisters the functions of the reloaded files and
INVALIDATES the references the other files hold (Functions#unregisterFunction
-> FunctionReference#invalidate), which is what produced the original
"magma_cmd is not defined" / "Function ... is already registered in global"
failures.

Stale or duplicate copies are disabled with the leading "-" prefix
(ScriptLoader.DISABLED_SCRIPT_PREFIX) instead of being deleted, so the old
version can be re-enabled if something goes wrong.

Usage:
    python3 tools/deploy_tokira.py --target /path/to/plugins/Skript/scripts
    python3 tools/deploy_tokira.py --target DIR --dry-run
    python3 tools/deploy_tokira.py --target DIR \\
        --rcon-host 127.0.0.1 --rcon-port 25575 --rcon-password secret

Without RCON credentials the script prints the console command that has to be
run by hand; nothing is reloaded silently.
"""

import argparse
import os
import re
import shutil
import socket
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import check_skript_functions as checker  # noqa: E402
import lint_skript_structure as linter  # noqa: E402
import verify_sword_identity as verifier  # noqa: E402

SCRIPT_SET = checker.SCRIPT_SET
SHARED_PROVIDER = checker.SHARED_PROVIDER

# Name fragments that identify a script as part of THIS set.  A leftover copy
# of one of them in the target directory is a stale duplicate and gets
# disabled.
#
# These have to be SPECIFIC.  A loose fragment such as "sword" would also
# match an unrelated script of the user ("legendary_swords.sk") and the tool
# would silently disable it.  The list therefore only holds the project name
# and the full sword names; a file that merely happens to use one of the
# words is caught by the function clash check further down, which is the
# check that actually matters (a duplicate global signature is a hard
# Skript error).
TOKIRA_MARKERS = (
    "tokira",
    "magma cleaver",
    "gale rapier",
    "venom fang",
    "brine cutlass",
    "bramble blade",
)


def normalise_name(name):
    """Lower case a file name and turn _ and - into spaces.

    "01_magma_cleaver (2).sk" -> "01 magma cleaver (2).sk"
    """
    return re.sub(r"[_-]+", " ", name.lower())


# --------------------------------------------------------------------------- #
#  RCON (Source RCON protocol)
# --------------------------------------------------------------------------- #
class Rcon(object):
    def __init__(self, host, port, password, timeout=10):
        self.sock = socket.create_connection((host, port), timeout)
        self.sock.settimeout(timeout)
        self.i = 0
        self.password = password
        self._send(3, password)

    def _send(self, kind, body):
        self.i += 1
        payload = struct.pack("<ii", self.i, kind) + body.encode("utf-8") + b"\x00\x00"
        self.sock.sendall(struct.pack("<i", len(payload)) + payload)
        return self.i

    def _recv(self):
        raw = self._recv_exact(4)
        (length,) = struct.unpack("<i", raw)
        data = self._recv_exact(length)
        (_id, kind) = struct.unpack("<ii", data[:8])
        return kind, data[8:-2].decode("utf-8", "replace")

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise IOError("rcon connection closed")
            buf += chunk
        return buf

    def cmd(self, command):
        self._send(2, command)
        while True:
            kind, body = self._recv()
            if kind == 0:
                return body

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
#  helpers
# --------------------------------------------------------------------------- #
def global_functions_of(path):
    """Names of the GLOBAL functions a script declares."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except (IOError, UnicodeDecodeError):
        return set()
    names = set()
    for line in text.split("\n"):
        if not line or line[0].isspace():
            continue
        m = re.match(r"^function\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", line)
        if m:
            names.add(m.group(1))
    return names


def disable(path):
    """Disable a script with the leading '-' prefix (idempotent)."""
    directory = os.path.dirname(path)
    name = os.path.basename(path)
    if name.startswith("-"):
        return path
    target = os.path.join(directory, "-" + name)
    if os.path.exists(target):
        os.remove(target)
    os.rename(path, target)
    return target


def main():
    ap = argparse.ArgumentParser(description="deploy the Tokira Sword script set")
    ap.add_argument("--target", required=True,
                    help="the Skript scripts directory on the server")
    ap.add_argument("--rcon-host", default=None)
    ap.add_argument("--rcon-port", type=int, default=25575)
    ap.add_argument("--rcon-password", default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="only print what would happen")
    ap.add_argument("--no-reload", action="store_true",
                    help="copy the files but do not reload the scripts")
    args = ap.parse_args()

    target = os.path.abspath(args.target)
    if not os.path.isdir(target):
        print("ERROR: %s is not a directory" % target)
        return 2

    # ---- 1. verify the source set before touching the server ---------------
    print("[1/4] verifying the source set ...")
    rc = checker.main(["check_skript_functions.py", "--strict", ROOT])
    if rc != 0:
        print("ERROR: the source set does not pass the checker - nothing deployed.")
        return 1
    # The identity of a sword has to be the unforgeable marker and nothing
    # else, so the behavioural verification runs before every deployment.
    rc = verifier.main(["verify_sword_identity.py", ROOT])
    if rc != 0:
        print("ERROR: the sword identity verification failed - nothing deployed.")
        return 1
    # The real Skript parser is not available here, so the shape of the
    # scripts is checked instead - a parse error takes a whole file down.
    rc = linter.main(["lint_skript_structure.py", ROOT])
    if rc != 0:
        print("ERROR: the structural lint failed - nothing deployed.")
        return 1
    # The shared core has to know EVERY sword of the set.  An older shared
    # core does not have the branch of the newest sword, so
    # tokira_sword_item() answers with a plain "iron sword" and the player
    # gets a sword without a name, without a marker and without abilities.
    # That is the failure this deployment has to make impossible.
    shared_text = open(os.path.join(ROOT, SHARED_PROVIDER),
                       encoding="utf-8").read()
    for sid, marker in (("magma_cleaver", "91001"), ("gale_rapier", "91002"),
                        ("venom_fang", "91003"), ("brine_cutlass", "91004"),
                        ("bramble_blade", "91005")):
        if ('"%s"' % sid) not in shared_text:
            print("ERROR: %s does not know the sword %s - the shared core is "
                  "too old. Nothing deployed." % (SHARED_PROVIDER, sid))
            return 1
        if marker not in shared_text:
            print("ERROR: %s does not carry the marker %s of %s - the shared "
                  "core is too old. Nothing deployed."
                  % (SHARED_PROVIDER, marker, sid))
            return 1

    # ---- 2. find stale / duplicate copies ----------------------------------
    print("[2/4] looking for stale or duplicate copies in %s ..." % target)
    ours = set(SCRIPT_SET)
    shared_names = set()
    for s in SCRIPT_SET:
        if s == SHARED_PROVIDER:
            shared_names = global_functions_of(os.path.join(ROOT, s))
            break

    to_disable = []
    for entry in sorted(os.listdir(target)):
        if not entry.endswith(".sk"):
            continue
        if entry.startswith("-"):
            continue
        if entry in ours:
            continue
        low = normalise_name(entry)
        is_tokira = any(m in low for m in TOKIRA_MARKERS)
        clashes = global_functions_of(os.path.join(target, entry)) & shared_names
        if is_tokira or clashes:
            reason = []
            if is_tokira:
                reason.append("looks like a copy of this set")
            if clashes:
                reason.append("declares shared helpers: %s" % ", ".join(sorted(clashes)))
            to_disable.append((entry, "; ".join(reason)))

    if not to_disable:
        print("      none")
    for entry, reason in to_disable:
        print("      - %s  (%s)" % (entry, reason))

    # ---- 3. copy the complete set -----------------------------------------
    print("[3/4] copying the complete set ...")
    if args.dry_run:
        for entry, _ in to_disable:
            print("      would disable  %s" % entry)
        for s in SCRIPT_SET:
            print("      would install %s" % s)
        print()
        print("DRY RUN - nothing was changed.")
        return 0

    for entry, _ in to_disable:
        disable(os.path.join(target, entry))
        print("      disabled  %s" % entry)
    for s in SCRIPT_SET:
        src = os.path.join(ROOT, s)
        dst = os.path.join(target, s)
        shutil.copyfile(src, dst)
        print("      installed %s" % s)

    # ---- 4. full reload ----------------------------------------------------
    print("[4/4] reloading the WHOLE script set ...")
    if args.no_reload:
        print("      skipped (--no-reload).  Run '/skript reload' in the console.")
        return 0

    if args.rcon_host and args.rcon_password:
        try:
            rcon = Rcon(args.rcon_host, args.rcon_port, args.rcon_password)
            out = rcon.cmd("skript reload")
            rcon.close()
            print("      skript reload -> %s" % (out.strip() or "(no output)"))
        except Exception as exc:                       # noqa: BLE001
            print("      ERROR: could not reload through RCON: %s" % exc)
            print("      Run '/skript reload' in the server console.")
            return 1
    else:
        print("      no RCON credentials given - run this in the server console:")
        print("          /skript reload")
        print("      (a FULL reload - not '/skript reload <file>' - because the")
        print("       seven scripts share one global function registry)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
