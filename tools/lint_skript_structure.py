#!/usr/bin/env python3
"""
lint_skript_structure.py - structural lint for the Tokira Skript set.

WHY THIS TOOL EXISTS
--------------------
Skript only parses a script when the server loads it, so a structural
mistake (a block opener without a body, an `else` that closes nothing, an
unbalanced quote, a stray tab) is only found on the live server - and a
parse error takes the WHOLE file down, including the shared helpers that
the other three sword scripts call.

There is no Java toolchain in this checkout, so the real Skript parser
cannot be run here.  This lint checks the SHAPE of the scripts instead:

  * no tab characters and no trailing whitespace
  * every indentation is a multiple of four spaces
  * every string literal is balanced
  * every block opener ("... :") is followed by a deeper indented body
  * every "else" / "elif" closes an "if" that sits at the same level
  * every "return" sits inside a function that declares a return type
  * no numbered argument inside a chained condition (take it into a
    variable first - Skript parses a chain differently)

That is not a parser, but it catches the mistakes that actually break a
deployment, and it runs on every machine.

Usage:
    python3 tools/lint_skript_structure.py [ROOT_DIR]

Exit codes: 0 = ok, 1 = problems found, 2 = missing files.
"""

import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.dirname(HERE)

SCRIPT_SET = [
    "00_tokira_shared.sk",
    "00_tokira_worldguard_guard.sk",
    "01_magma_cleaver (2).sk",
    "02_gale_rapier (1).sk",
    "03_venom_fang.sk",
    "06_brine_cutlass.sk",
    "07_bramble_blade.sk",
]


def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def lint(name, lines, problems):
    ind = [len(l) - len(l.lstrip(" ")) if l.strip() else -1 for l in lines]

    for i, line in enumerate(lines, 1):
        if "\t" in line:
            problems.append("%s:%d tab character" % (name, i))
        if line != line.rstrip():
            problems.append("%s:%d trailing whitespace" % (name, i))
        if line.strip() and ind[i - 1] % 4 != 0:
            problems.append("%s:%d indentation %d is not a multiple of 4"
                            % (name, i, ind[i - 1]))

    for i, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith("#"):
            continue
        n, j = 0, 0
        while j < len(line):
            if line[j] == "\\":
                j += 2
                continue
            if line[j] == '"':
                n += 1
            j += 1
        if n % 2 != 0:
            problems.append("%s:%d unbalanced quotes: %s" % (name, i, s[:70]))

    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#") or not s.endswith(":") or s.endswith("::"):
            continue
        nxt = None
        for j in range(i + 1, len(lines)):
            if lines[j].strip() == "":
                continue
            nxt = j
            break
        if nxt is None:
            continue
        if ind[nxt] <= ind[i]:
            problems.append("%s:%d block opener has no deeper body: %s"
                            % (name, i + 1, s[:60]))

    for i, line in enumerate(lines):
        s = line.strip()
        if not (s.startswith("else") or s.startswith("elif")):
            continue
        level = ind[i]
        owner = None
        for j in range(i - 1, -1, -1):
            if ind[j] == -1:
                continue
            if ind[j] < level:
                break
            if ind[j] == level:
                cand = lines[j].strip()
                if cand.endswith(":") and (cand.startswith("if ")
                                           or cand.startswith("else")
                                           or cand.startswith("elif")):
                    owner = cand
                break
        if owner is None:
            problems.append("%s:%d else/elif without an if at the same level: %s"
                            % (name, i + 1, s[:60]))

    # --- the two rules the live server complained about -------------------
    #
    # 1. A "return" is only allowed inside a function.  A function that
    #    declares no return type may not contain a "return" at all - the
    #    server answers "The return effect can only be used in functions".
    # 2. "arg-1" is ambiguous: Skript parses it as the single "arg"
    #    expression MINUS 1, and a command with more than one argument
    #    rejects the single "arg" ("This command has multiple arguments").
    #    The safe form is "argument 1".
    in_function = False
    function_has_type = False
    function_indent = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^(local\s+)?function\s+[A-Za-z_][A-Za-z0-9_]*\s*\(", s)
        if m:
            in_function = True
            function_indent = ind[i]
            function_has_type = bool(re.search(r"\)\s*(?:::|returns)\s*\S+\s*:$", s))
            continue
        if in_function and ind[i] != -1 and ind[i] <= function_indent:
            in_function = False
        if re.match(r"^return\b", s):
            if not in_function:
                problems.append("%s:%d return outside a function" % (name, i + 1))
            elif not function_has_type:
                problems.append(
                    "%s:%d return in a function without a return type "
                    "(use if/else instead)" % (name, i + 1))
        # 'arg-N' is parsed as the single 'arg' expression MINUS N when the
        # expression may contain arithmetic.  A single condition is parsed
        # without arithmetic and is fine, but a CHAINED condition ('and',
        # 'or') is parsed with arithmetic - and then the single 'arg' is
        # used, which a command with more than one argument rejects.
        if re.search(r"\barg(ument)?[ -]\d", s) and re.search(r"\b(and|or)\b", s):
            problems.append(
                "%s:%d a numbered argument inside a chained condition is not"
                " parsed - take it into a variable first: %s" % (name, i + 1, s[:60]))

    # --- the three rules the live server complained about ------------------
    #
    #  3. "loop while <condition>" does not exist in Skript.  A loop is
    #     "loop <expression>", "loop <number> times" or "loop <range>".
    #  4. A time unit cannot follow a VARIABLE.  "5 seconds" is a valid
    #     timespan, but "{_seconds} seconds" is NOT - the unit belongs to
    #     the literal number.  A duration that is only known at runtime has
    #     to be carried by a timespan variable.
    #  5. "loop-value" without an index is ambiguous as soon as two loops
    #     are open at the same time.  The index counts the open loops.
    loop_stack = []
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if re.match(r"^loop\s+while\b", s):
            problems.append("%s:%d 'loop while' does not exist in Skript - "
                            "use a counted loop" % (name, i + 1))
        if re.search(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}\s+"
                     r"(second|seconds|minute|minutes|hour|hours|day|days|"
                     r"week|weeks|tick|ticks|millisecond|milliseconds)\b", s):
            problems.append("%s:%d a time unit cannot follow a variable - "
                            "'{_x} seconds' is not a timespan, use a timespan "
                            "variable" % (name, i + 1))

        ind = len(line) - len(line.lstrip(" "))
        while loop_stack and loop_stack[-1] >= ind:
            loop_stack.pop()
        if (re.search(r"\bloop-value\b(?!\s*-?\d)", s) and len(loop_stack) > 1):
            problems.append(
                "%s:%d a plain loop-value is ambiguous here - %d loops are "
                "open, use loop-value-2/3/etc.: %s"
                % (name, i + 1, len(loop_stack), s[:60]))
        if re.match(r"^loop\s+", s):
            loop_stack.append(ind)


def main(argv):
    root = os.path.abspath(argv[1]) if len(argv) > 1 else DEFAULT_ROOT
    problems = []
    checked = 0
    for s in SCRIPT_SET:
        p = os.path.join(root, s)
        if not os.path.exists(p):
            print("MISSING %s" % p)
            return 2
        lint(s, read(p).split("\n"), problems)
        checked += 1

    print("=" * 78)
    print("TOKIRA SCRIPT SET - STRUCTURAL LINT")
    print("=" * 78)
    print("root: %s" % root)
    print("files: %d" % checked)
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
    print("  * no tabs, no trailing whitespace, indentation in steps of four")
    print("  * every string literal is balanced")
    print("  * every block opener has a body")
    print("  * every else/elif closes an if at its own level")
    print("  * every return sits in a function that declares a return type")
    print("  * no numbered argument inside a chained condition")
    print("  * no 'loop while' (Skript has no such loop)")
    print("  * no time unit behind a variable ('{_x} seconds' is no timespan)")
    print("  * no ambiguous plain loop-value inside nested loops")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
