#!/usr/bin/env python3
"""Measure the custom code a finding would replace: size, rough complexity, and git churn.

Usage (run from the repo root):
  python3 <skill-dir>/scripts/measure.py app/recurrence.py:12-140 app/schedule.py
  python3 <skill-dir>/scripts/measure.py --json app/retry.py:1-80 lib/http.py:40-95

Each SPEC is PATH, PATH:START-END or PATH:START (to the end of the file).

Per spec it prints:
  code      non-blank, non-comment lines (the number a finding's "lines removed" starts from)
  comments  comment and docstring lines
  branches  decision points (if/elif/for/while/case/catch/except, && || and/or, ternaries):
            a rough cyclomatic proxy, comparable before and after on the same language
  defs      functions and methods defined in the range
  churn     whole-file git history: commits, commits in the last 12 months, commits whose
            subject looks like a fix, distinct authors, and the last change date

If lizard or radon is installed, prefer its cyclomatic numbers and say so in the finding.
Read-only. Standard library only (Python 3.8+).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

HASH_COMMENT = {"py", "rb", "sh", "bash", "zsh", "yaml", "yml", "toml", "r", "pl", "ex", "exs", "tf"}
SLASH_COMMENT = {"js", "jsx", "ts", "tsx", "mjs", "cjs", "go", "java", "kt", "scala", "rs", "c", "cc", "cpp", "h",
                 "hpp", "cs", "swift", "dart", "php", "vue", "svelte", "astro", "css", "scss", "less"}
BRANCH_RE = re.compile(
    r"\b(if|elif|else\s+if|for|foreach|while|case|catch|except|when|unless|until|rescue)\b|&&|\|\||\?\?|\band\b|\bor\b"
    r"|\?\s*[^:?\n]+\s*:"
)
DEF_RE = re.compile(r"^\s*(async\s+)?(def|func|fn|function)\b|=>\s*[{(]?|^\s*(public|private|protected|static|\s)*[\w<>\[\],]+\s+\w+\s*\([^;]*\)\s*\{\s*$")
FIX_RE = re.compile(r"(?i)\b(fix(e[sd])?|bug|hotfix|patch|regression|revert|broken|crash|incident)\b")


def parse_spec(spec):
    m = re.match(r"^(.*?):(\d+)(?:-(\d+))?$", spec)
    if m and os.path.isfile(m.group(1)):
        start = int(m.group(2))
        end = int(m.group(3)) if m.group(3) else None
        return m.group(1), start, end
    return spec, 1, None


def classify(lines, ext):
    """Split lines into code / comment / blank, with a small state machine per comment style."""
    code, comments = [], 0
    in_block = False
    in_doc = None
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        if ext in SLASH_COMMENT:
            if in_block:
                comments += 1
                if "*/" in s:
                    in_block = False
                continue
            if s.startswith("//"):
                comments += 1
                continue
            if s.startswith("/*"):
                comments += 1
                in_block = "*/" not in s[2:]
                continue
        elif ext in HASH_COMMENT:
            if ext == "py":
                if in_doc:
                    comments += 1
                    if in_doc in s:
                        in_doc = None
                    continue
                for q in ('"""', "'''"):
                    if s.startswith(q) or re.match(r"^[rRbBuU]{1,2}" + q, s):
                        comments += 1
                        body = s.split(q, 1)[1]
                        if q not in body:
                            in_doc = q
                        break
                else:
                    if s.startswith("#"):
                        comments += 1
                    else:
                        code.append(raw)
                continue
            if s.startswith("#"):
                comments += 1
                continue
        elif ext == "sql" and s.startswith("--"):
            comments += 1
            continue
        code.append(raw)
    return code, comments


def strip_strings(line):
    return re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`", "''", line)


def git(args):
    try:
        return subprocess.run(["git"] + args, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def churn(path):
    out = git(["log", "--follow", "--format=%ad%x09%an%x09%s", "--date=short", "--", path])
    rows = [r.split("\t", 2) for r in out.splitlines() if r.count("\t") >= 2]
    if not rows:
        return None
    since = git(["log", "--follow", "--since=12.months", "--format=%h", "--", path]).split()
    return dict(
        commits=len(rows),
        last_12_months=len(since),
        fix_commits=sum(1 for r in rows if FIX_RE.search(r[2])),
        authors=len({r[1] for r in rows}),
        last_change=rows[0][0],
        first_commit=rows[-1][0],
    )


def measure(spec):
    path, start, end = parse_spec(spec)
    if not os.path.isfile(path):
        return dict(spec=spec, error="no such file")
    with open(path, encoding="utf-8", errors="replace") as fh:
        all_lines = fh.read().splitlines()
    end = min(end or len(all_lines), len(all_lines))
    lines = all_lines[start - 1:end]
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    code, comments = classify(lines, ext)
    branches = sum(len(BRANCH_RE.findall(strip_strings(line))) for line in code)
    defs = sum(1 for line in code if DEF_RE.search(line))
    return dict(spec=spec, path=path, start=start, end=end, lines=len(lines), code=len(code),
                comments=comments, blank=len(lines) - len(code) - comments, branches=branches, defs=defs,
                churn=churn(path))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("specs", nargs="+", metavar="SPEC")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = ap.parse_args()
    rows = [measure(s) for s in args.specs]
    ok = [r for r in rows if "error" not in r]
    total = dict(code=sum(r["code"] for r in ok), comments=sum(r["comments"] for r in ok),
                 branches=sum(r["branches"] for r in ok), defs=sum(r["defs"] for r in ok),
                 files=len({r["path"] for r in ok}))
    if args.json:
        json.dump(dict(specs=rows, total=total), sys.stdout, indent=1)
        print()
        return
    print("%-58s %6s %6s %8s %5s  %s" % ("spec", "code", "cmnts", "branches", "defs", "churn (commits / 12mo / fixes / authors / last)"))
    for r in rows:
        if "error" in r:
            print("%-58s  %s" % (r["spec"][:58], r["error"]))
            continue
        c = r["churn"]
        cs = "%d / %d / %d / %d / %s" % (c["commits"], c["last_12_months"], c["fix_commits"], c["authors"], c["last_change"]) if c else "(not in git)"
        print("%-58s %6d %6d %8d %5d  %s" % (r["spec"][-58:], r["code"], r["comments"], r["branches"], r["defs"], cs))
    print("%-58s %6d %6d %8d %5d  (%d files)" % ("TOTAL", total["code"], total["comments"], total["branches"], total["defs"], total["files"]))


if __name__ == "__main__":
    main()
