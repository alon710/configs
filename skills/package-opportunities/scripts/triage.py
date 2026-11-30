#!/usr/bin/env python3
"""Validate findings, build the triage page, and turn triage decisions into a ledger.

Usage:
  python3 <skill-dir>/scripts/triage.py check  findings.json
  python3 <skill-dir>/scripts/triage.py build  findings.json --out <dir>
  python3 <skill-dir>/scripts/triage.py ledger findings.json decisions.json --out <dir>

check   validates findings.json against the schema in REFERENCE.md. Errors exit 1; warnings don't.
build   runs check, then writes <dir>/triage.html (the page to publish as an artifact; the host adds
        the document skeleton) and <dir>/triage-local.html (a complete file to open in any browser).
ledger  merges decisions (the page's exported JSON, or the rows read back from the artifact's
        `triage` collection) into <dir>/<report-id>.md and <dir>/<report-id>.json. Later runs read
        these so rejected findings are not raised again.

Standard library only (Python 3.8+).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
DOMAINS = ["dates", "data", "storage", "database", "queues", "validation", "state", "parsing", "auth", "networking",
           "documents", "search", "testing", "config", "formatting", "utilities"]
VERDICTS = ["use-builtin", "use-existing", "adopt", "replace", "keep-custom"]
PRIORITY = ["P1", "P2", "P3"]
IMPACT = ["high", "medium", "low"]
EFFORT = ["quick-win", "small", "medium", "large"]
RISK = ["low", "medium", "high"]
CONFIDENCE = ["high", "medium", "low"]
ROLES = ["recommended", "alternative", "rejected"]
MAP_STATUS = ["opportunity", "partial", "covered", "keep-custom", "not-present"]
STATUS = {"approve": "Approved", "investigate": "Investigate", "reject": "Rejected", "addressed": "Already addressed"}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        sys.exit("cannot read %s: %s" % (path, exc))


def validate(data):
    errors, warnings = [], []
    if not isinstance(data, dict) or not isinstance(data.get("report"), dict) or not isinstance(data.get("findings"), list):
        return ["top level must be {\"report\": {...}, \"findings\": [...]}"], warnings
    r = data["report"]
    if not isinstance(r.get("id"), str) or not re.match(r"^[a-z0-9][a-z0-9-]{0,80}$", r["id"]):
        errors.append("report.id must be a lowercase slug, e.g. 2026-11-30-billing-api")
    if not r.get("title"):
        errors.append("report.title is required (the project's name)")
    if r.get("sourceUrl") and not str(r["sourceUrl"]).startswith("https://"):
        errors.append("report.sourceUrl must start with https:// (use {path}, {start}, {end} placeholders)")
    if not r.get("summary"):
        warnings.append("report.summary is empty: the page opens with it")
    doms = r.get("domains")
    if not doms:
        warnings.append("report.domains is missing: the domain map will be derived from findings only")
    else:
        for d in doms:
            if d.get("key") not in DOMAINS:
                errors.append("report.domains: unknown key %r" % d.get("key"))
            if d.get("status") not in MAP_STATUS:
                errors.append("report.domains[%s].status must be one of %s" % (d.get("key"), ", ".join(MAP_STATUS)))
    seen = set()
    for i, f in enumerate(data["findings"]):
        fid = f.get("id") if isinstance(f, dict) else None
        where = "finding %s" % (fid or "#%d" % (i + 1))
        if not isinstance(f, dict):
            errors.append("%s is not an object" % where)
            continue
        if not isinstance(fid, str) or not SLUG.match(fid):
            errors.append("%s: id must be a lowercase slug of 2-64 chars (letters, digits, hyphens)" % where)
        elif fid in seen:
            errors.append("%s: duplicate id" % where)
        seen.add(fid)
        if not f.get("title"):
            errors.append("%s: title is required" % where)
        if f.get("domain") not in DOMAINS:
            errors.append("%s: domain must be one of %s" % (where, ", ".join(DOMAINS)))
        v = f.get("verdict")
        if v not in VERDICTS:
            errors.append("%s: verdict must be one of %s" % (where, ", ".join(VERDICTS)))
            continue
        cur = f.get("current") or {}
        rec = f.get("recommendation") or {}
        est = f.get("estimate") or {}
        mig = f.get("migration") or {}
        pkgs = rec.get("packages") or []
        locs = cur.get("locations") or []
        if not locs or not all(isinstance(l, dict) and l.get("path") for l in locs):
            errors.append("%s: current.locations needs at least one {path, lines} you have read" % where)
        for p in pkgs:
            if not p.get("name"):
                errors.append("%s: every package needs a name" % where)
            if p.get("role") and p["role"] not in ROLES:
                errors.append("%s: package %s role must be one of %s" % (where, p.get("name"), ", ".join(ROLES)))
        if v == "keep-custom":
            if not f.get("rationale"):
                errors.append("%s: keep-custom needs a rationale (why the custom code wins)" % where)
            continue
        for key, allowed in (("priority", PRIORITY), ("impact", IMPACT), ("effort", EFFORT), ("risk", RISK), ("confidence", CONFIDENCE)):
            if f.get(key) not in allowed:
                errors.append("%s: %s must be one of %s" % (where, key, ", ".join(allowed)))
        if not f.get("summary"):
            warnings.append("%s: summary is empty" % where)
        if not rec.get("approach"):
            errors.append("%s: recommendation.approach is required (the concrete change, naming the API)" % where)
        for key in ("linesRemoved", "linesAdded"):
            if not isinstance(est.get(key), int) or est[key] < 0:
                errors.append("%s: estimate.%s must be a whole number >= 0" % (where, key))
        if isinstance(est.get("linesRemoved"), int) and isinstance(cur.get("codeLines"), int) and est["linesRemoved"] > cur["codeLines"]:
            warnings.append("%s: linesRemoved (%d) is more than the measured codeLines (%d)" % (where, est["linesRemoved"], cur["codeLines"]))
        if cur.get("codeLines") is None:
            warnings.append("%s: current.codeLines is missing (run measure.py on the locations)" % where)
        if not cur.get("evidence"):
            warnings.append("%s: current.evidence is empty (paste the snippet or count that proves it)" % where)
        if v in ("adopt", "replace"):
            recd = [p for p in pkgs if p.get("role") == "recommended"]
            if not recd:
                errors.append("%s: %s needs a package with role \"recommended\"" % (where, v))
            for p in recd:
                missing = [k for k in ("checked", "license", "latestRelease") if not p.get(k)]
                if missing:
                    errors.append("%s: recommended package %s lacks %s (run pkg_facts.py; never from memory)" % (where, p.get("name"), ", ".join(missing)))
                if p.get("flags"):
                    warnings.append("%s: recommended package %s has flags (%s): say why it is still the pick" % (where, p.get("name"), "; ".join(p["flags"])))
            if v == "adopt" and not est.get("depsAdded"):
                warnings.append("%s: verdict adopt but estimate.depsAdded is 0" % where)
        if v == "use-existing" and not pkgs:
            warnings.append("%s: use-existing should name the dependency it uses (as a package entry)" % where)
        if v == "use-builtin" and est.get("depsAdded"):
            warnings.append("%s: use-builtin should not add dependencies" % where)
        if f.get("priority") == "P1" and (f.get("effort") == "large" or f.get("risk") == "high"):
            warnings.append("%s: P1 with %s: P1 means low or medium risk and at most medium effort" % (where, "large effort" if f.get("effort") == "large" else "high risk"))
        if not mig.get("steps"):
            warnings.append("%s: migration.steps is empty" % where)
        if not mig.get("verification"):
            warnings.append("%s: migration.verification is empty (how parity is proven)" % where)
    return errors, warnings


def summary(data):
    fs = data["findings"]
    opp = [f for f in fs if f.get("verdict") != "keep-custom"]
    net = sum((f.get("estimate") or {}).get("linesRemoved", 0) - (f.get("estimate") or {}).get("linesAdded", 0) for f in opp)
    by = lambda k, vals: ", ".join("%s %d" % (v, sum(1 for f in opp if f.get(k) == v)) for v in vals)
    added = sum((f.get("estimate") or {}).get("depsAdded", 0) or 0 for f in opp)
    removed = sum((f.get("estimate") or {}).get("depsRemoved", 0) or 0 for f in opp)
    return ("%d findings: %d opportunities, %d keep custom\n  priority: %s\n  verdict: %s\n  net lines removed: %d\n  dependencies: +%d / -%d"
            % (len(fs), len(opp), len(fs) - len(opp), by("priority", PRIORITY), by("verdict", VERDICTS[:-1]), net, added, removed))


def cmd_check(args):
    data = load(args.findings)
    errors, warnings = validate(data)
    for w in warnings:
        print("warning: " + w)
    for e in errors:
        print("ERROR: " + e)
    if not errors:
        print(summary(data))
    print("%d errors, %d warnings" % (len(errors), len(warnings)))
    return data, errors


def cmd_build(args):
    data, errors = cmd_check(args)
    if errors:
        sys.exit(1)
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as fh:
        tpl = fh.read()
    title = "%s package triage" % data["report"]["title"]
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = tpl.replace("__TITLE__", html.escape(title)).replace("__REPORT_DATA__", payload)
    os.makedirs(args.out, exist_ok=True)
    frag = os.path.join(args.out, "triage.html")
    with open(frag, "w", encoding="utf-8") as fh:
        fh.write(page)
    head, sep, rest = page.partition("</style>")
    local = ("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
             "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">\n"
             + head + sep + "\n</head>\n<body>\n" + rest + "\n</body>\n</html>\n")
    standalone = os.path.join(args.out, "triage-local.html")
    with open(standalone, "w", encoding="utf-8") as fh:
        fh.write(local)
    size = os.path.getsize(frag)
    print("wrote %s (%d KB)\nwrote %s" % (os.path.abspath(frag), size // 1024, os.path.abspath(standalone)))
    if size > 4 * 1024 * 1024:
        print("warning: the page is over 4 MB; trim evidence snippets")


def read_decisions(path):
    raw = load(path)
    src = raw
    if isinstance(raw, dict):
        for key in ("decisions", "docs", "documents", "items", "results", "rows"):
            if key in raw:
                src = raw[key]
                break
    out = {}
    if isinstance(src, dict):
        items = src.items()
    elif isinstance(src, list):
        items = []
        for row in src:
            if not isinstance(row, dict):
                continue
            rid = row.get("id") or (row.get("path") or "").rsplit("/", 1)[-1]
            items.append((rid, row.get("data") if isinstance(row.get("data"), dict) else row))
    else:
        items = []
    for rid, v in items:
        if isinstance(v, dict) and v.get("status") in STATUS:
            out[rid] = dict(status=v["status"], note=str(v.get("note") or v.get("reason") or ""), updatedAt=v.get("updatedAt"))
    return out


def cmd_ledger(args):
    data = load(args.findings)
    r = data["report"]
    dec = read_decisions(args.decisions)
    unknown = sorted(set(dec) - {f.get("id") for f in data["findings"]})
    fs = data["findings"]
    rank = lambda f: (PRIORITY.index(f["priority"]) if f.get("priority") in PRIORITY else 9,
                      -((f.get("estimate") or {}).get("linesRemoved", 0) - (f.get("estimate") or {}).get("linesAdded", 0)))
    counts = {k: sum(1 for f in fs if dec.get(f["id"], {}).get("status") == k) for k in STATUS}
    untriaged = [f for f in fs if f["id"] not in dec]
    stamps = sorted(d["updatedAt"] for d in dec.values() if d.get("updatedAt"))
    lines = ["# Package opportunities ledger: %s" % r.get("title", ""), "",
             "- Report: `%s`, generated %s from %s %s" % (r.get("id"), r.get("generated", "?"), r.get("repo", ""), r.get("ref", "")),
             "- Scope: %s" % r.get("scope", "(whole repo)"),
             "- Triaged: %s. %s, untriaged %d" % ((stamps[-1][:10] if stamps else "not yet"), ", ".join("%s %d" % (STATUS[k].lower(), counts[k]) for k in STATUS), len(untriaged)),
             "- Recorded: %s" % date.today().isoformat(), ""]

    def pk(f):
        return ", ".join(p["name"] for p in (f.get("recommendation") or {}).get("packages") or [] if p.get("role") == "recommended") or "-"

    def net(f):
        e = f.get("estimate") or {}
        return e.get("linesRemoved", 0) - e.get("linesAdded", 0)

    def fmt_net(n):
        return "-%d" % n if n > 0 else ("+%d" % -n if n < 0 else "0")

    approved = sorted([f for f in fs if dec.get(f["id"], {}).get("status") == "approve"], key=rank)
    if approved:
        lines += ["## Approved (in this order)", "", "| # | Finding | id | Domain | Verdict | Net lines | Effort | Risk | Packages | Note |", "|---|---|---|---|---|---|---|---|---|---|"]
        for i, f in enumerate(approved, 1):
            note = dec[f["id"]]["note"].replace("|", "\\|").replace("\n", " ")
            lines.append("| %d | %s | `%s` | %s | %s | %s | %s | %s | %s | %s |" % (i, f["title"].replace("|", "\\|"), f["id"], f.get("domain"), f.get("verdict"),
                         fmt_net(net(f)), f.get("effort", "-"), f.get("risk", "-"), pk(f), note))
        lines.append("")
    for status, head in (("investigate", "Investigate"), ("reject", "Rejected (do not raise again unless the premise changes)"), ("addressed", "Already addressed")):
        items = sorted([f for f in fs if dec.get(f["id"], {}).get("status") == status], key=rank)
        if not items:
            continue
        lines += ["## " + head, ""]
        for f in items:
            note = dec[f["id"]]["note"].strip()
            lines.append("- **%s** (`%s`, %s)%s" % (f["title"], f["id"], f.get("domain"), ": " + note if note else ""))
        lines.append("")
    open_items = [f for f in untriaged if f.get("verdict") != "keep-custom"]
    if open_items:
        lines += ["## Untriaged", ""] + ["- %s (`%s`)" % (f["title"], f["id"]) for f in sorted(open_items, key=rank)] + [""]
    keep = [f for f in fs if f.get("verdict") == "keep-custom"]
    if keep:
        lines += ["## Keep custom (recorded so later runs skip them)", ""]
        lines += ["- **%s** (`%s`): %s" % (f["title"], f["id"], (f.get("rationale") or "").strip()) for f in keep] + [""]
    if unknown:
        lines += ["## Decisions with no matching finding", "", "- " + ", ".join("`%s`" % u for u in unknown), ""]
    os.makedirs(args.out, exist_ok=True)
    md = os.path.join(args.out, "%s.md" % r["id"])
    js = os.path.join(args.out, "%s.json" % r["id"])
    with open(md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    merged = dict(data)
    merged["decisions"] = dec
    with open(js, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=1, ensure_ascii=False)
    print("wrote %s\nwrote %s" % (os.path.abspath(md), os.path.abspath(js)))
    print("approved %d, investigate %d, rejected %d, already addressed %d, untriaged %d" % (counts["approve"], counts["investigate"], counts["reject"], counts["addressed"], len(untriaged)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate findings.json")
    c.add_argument("findings")
    b = sub.add_parser("build", help="validate and write the triage page")
    b.add_argument("findings")
    b.add_argument("--out", required=True, help="output directory (the session scratch directory)")
    l = sub.add_parser("ledger", help="merge decisions into the ledger")
    l.add_argument("findings")
    l.add_argument("decisions")
    l.add_argument("--out", required=True, help="ledger directory, normally .context/package-opportunities")
    args = ap.parse_args()
    if args.cmd == "check":
        _, errors = cmd_check(args)
        sys.exit(1 if errors else 0)
    if args.cmd == "build":
        cmd_build(args)
    else:
        cmd_ledger(args)


if __name__ == "__main__":
    main()
