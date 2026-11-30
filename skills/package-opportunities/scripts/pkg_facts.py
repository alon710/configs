#!/usr/bin/env python3
"""Health facts for candidate packages, from public registries, so no package claim comes from memory.

Usage:
  python3 <skill-dir>/scripts/pkg_facts.py pypi:python-dateutil pypi:tenacity npm:zod npm:@tanstack/react-query
  python3 <skill-dir>/scripts/pkg_facts.py --json go:github.com/cenkalti/backoff/v4 cargo:serde > facts.json
  python3 <skill-dir>/scripts/pkg_facts.py --github npm:bullmq        # also archived / last push via `gh api`

SPEC is ECOSYSTEM:NAME[@VERSION]. Ecosystems: pypi, npm, go, cargo, maven, nuget, rubygems.
Without @VERSION the registry's default (latest stable) version is used.

Sources (all public, no credentials): deps.dev (versions, licences, advisories, dependency graph,
OpenSSF Scorecard, GitHub stars), api.npmjs.org and pypistats.org (downloads), registry.npmjs.org and
pypi.org (runtime support, types, native wheels). --github adds `gh api repos/<owner>/<repo>`.

Only query public third-party packages. Never pass the project's own private package names.
Standard library only (Python 3.8+).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

SYSTEMS = {"pypi": "PYPI", "npm": "NPM", "go": "GO", "cargo": "CARGO", "maven": "MAVEN", "nuget": "NUGET", "rubygems": "RUBYGEMS"}
UA = {"User-Agent": "package-opportunities-skill/1.0 (+https://skills.sh)", "Accept": "application/json"}
COPYLEFT = re.compile(r"(?i)\b(A?GPL|LGPL|SSPL|BUSL|BSL-1|Elastic|EUPL|OSL|CPAL|Commons-Clause|CC-BY-NC)")
WEAK_COPYLEFT = re.compile(r"(?i)\b(MPL|EPL|CDDL)")
NOW = datetime.now(timezone.utc)


def get(url, timeout=20, retry=True):
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 429 and retry:  # pypistats rate-limits bursts
            time.sleep(2)
            return get(url, timeout, retry=False)
        return None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def q(s):
    return urllib.parse.quote(s, safe="")


def when(ts):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def months_ago(dt):
    return None if dt is None else round((NOW - dt).days / 30.4, 1)


def parse_spec(spec):
    if ":" not in spec:
        raise SystemExit("bad spec %r: use ECOSYSTEM:NAME[@VERSION], e.g. pypi:httpx or npm:@scope/pkg@1.2.3" % spec)
    eco, rest = spec.split(":", 1)
    eco = eco.lower()
    if eco not in SYSTEMS:
        raise SystemExit("unknown ecosystem %r (known: %s)" % (eco, ", ".join(SYSTEMS)))
    version = None
    at = rest.rfind("@")
    if at > 0:  # an @ at index 0 is an npm scope
        rest, version = rest[:at], rest[at + 1:]
    if eco == "pypi":
        rest = re.sub(r"[-_.]+", "-", rest).lower()
    return eco, rest, version


def is_pre(eco, version):
    if eco == "pypi":
        return bool(re.search(r"(?i)(\.dev|a\d|b\d|rc\d|alpha|beta|preview)", version))
    return "-" in version.lstrip("v")


def facts(spec, with_github=False):
    eco, name, version = parse_spec(spec)
    system = SYSTEMS[eco]
    out = dict(spec=spec, ecosystem=eco, name=name, flags=[])
    pkg = get("https://api.deps.dev/v3/systems/%s/packages/%s" % (system, q(name)))
    if not pkg or "versions" not in pkg:
        out["error"] = "not found on deps.dev (check the name and ecosystem)"
        return out
    versions = pkg["versions"]
    default = next((v for v in versions if v.get("isDefault")), versions[-1] if versions else None)
    if default and is_pre(eco, default["versionKey"]["version"]):
        # deps.dev can mark a pre-release as default; prefer the newest stable release.
        stable = [v for v in versions if not is_pre(eco, v["versionKey"]["version"]) and v.get("publishedAt")]
        if stable:
            default = max(stable, key=lambda v: v["publishedAt"])
    chosen = next((v for v in versions if v["versionKey"]["version"] == version), None) if version else default
    if chosen is None:
        out["error"] = "version %s not found" % version
        return out
    dates = [when(v.get("publishedAt")) for v in versions]
    dates = [d for d in dates if d]
    latest_dt = max(dates) if dates else None
    out.update(
        version=chosen["versionKey"]["version"],
        published=(chosen.get("publishedAt") or "")[:10] or None,
        latest_release=latest_dt.date().isoformat() if latest_dt else None,
        months_since_release=months_ago(latest_dt),
        first_release=min(dates).date().isoformat() if dates else None,
        releases_total=len(versions),
        releases_12mo=sum(1 for d in dates if (NOW - d).days <= 365),
        deprecated=bool(chosen.get("isDeprecated")),
    )
    ver = get("https://api.deps.dev/v3/systems/%s/packages/%s/versions/%s" % (system, q(name), q(out["version"]))) or {}
    out["licenses"] = ver.get("licenses") or []
    out["advisories"] = ver.get("advisoryKeys") and [a.get("id") for a in ver["advisoryKeys"]] or []
    out["project_status"] = (ver.get("projectStatus") or {}).get("status")
    repo = next((p["projectKey"]["id"] for p in ver.get("relatedProjects") or [] if p.get("relationType") == "SOURCE_REPO"), None)
    if not repo:
        repo = next((re.sub(r"^https?://", "", l["url"]).rstrip("/") for l in ver.get("links") or [] if l.get("label") == "SOURCE_REPO"), None)
    out["repo"] = repo
    deps = get("https://api.deps.dev/v3/systems/%s/packages/%s/versions/%s:dependencies" % (system, q(name), q(out["version"])))
    if deps and "nodes" in deps:
        nodes = deps["nodes"]
        out["deps_direct"] = sum(1 for n in nodes if n.get("relation") == "DIRECT")
        out["deps_transitive"] = max(0, len(nodes) - 1)
    if repo and repo.startswith(("github.com/", "gitlab.com/", "bitbucket.org/")):
        proj = get("https://api.deps.dev/v3/projects/%s" % q(repo)) or {}
        out["stars"] = proj.get("starsCount")
        out["open_issues"] = proj.get("openIssuesCount")
        sc = proj.get("scorecard") or {}
        out["scorecard"] = sc.get("overallScore")
        checks = {c.get("name"): c.get("score") for c in sc.get("checks") or []}
        out["scorecard_maintained"] = checks.get("Maintained")
    # Ecosystem-specific extras
    if eco == "npm":
        dl = get("https://api.npmjs.org/downloads/point/last-week/%s" % name.replace("/", "%2F"))
        out["downloads_week"] = (dl or {}).get("downloads")
        meta = get("https://registry.npmjs.org/%s/%s" % (name.replace("/", "%2F"), q(out["version"]))) or {}
        out["engines"] = (meta.get("engines") or {}).get("node")
        out["types"] = bool(meta.get("types") or meta.get("typings") or (meta.get("exports") and "types" in json.dumps(meta.get("exports"))))
        out["esm_only"] = meta.get("type") == "module" and "require" not in json.dumps(meta.get("exports") or {})
        out["unpacked_kb"] = round(((meta.get("dist") or {}).get("unpackedSize") or 0) / 1024) or None
        if meta.get("deprecated"):
            out["deprecated"] = True
    elif eco == "pypi":
        dl = get("https://pypistats.org/api/packages/%s/recent" % name)
        out["downloads_week"] = ((dl or {}).get("data") or {}).get("last_week")
        meta = get("https://pypi.org/pypi/%s/%s/json" % (name, q(out["version"]))) or {}
        info = meta.get("info") or {}
        out["requires_python"] = info.get("requires_python") or None
        classifiers = info.get("classifiers") or []
        out["typed"] = "Typing :: Typed" in classifiers
        status = [c.split("::")[-1].strip() for c in classifiers if c.startswith("Development Status")]
        out["dev_status"] = status[0] if status else None
        wheels = [u.get("filename", "") for u in meta.get("urls") or [] if u.get("packagetype") == "bdist_wheel"]
        out["native"] = bool(wheels) and not any(w.endswith("-none-any.whl") for w in wheels)
        if info.get("license_expression"):
            out["licenses"] = [info["license_expression"]]
        if info.get("yanked"):
            out["flags"].append("yanked")
    if with_github and repo and repo.startswith("github.com/"):
        try:
            raw = subprocess.run(["gh", "api", "repos/" + repo.split("github.com/", 1)[1]], capture_output=True, text=True, timeout=30).stdout
            gh = json.loads(raw) if raw.strip() else {}
        except (OSError, ValueError, subprocess.SubprocessError):
            gh = {}
        if gh:
            out["archived"] = gh.get("archived")
            out["pushed_at"] = (gh.get("pushed_at") or "")[:10] or None
    # Red flags
    f = out["flags"]
    if out.get("deprecated"):
        f.append("deprecated")
    if out.get("archived"):
        f.append("archived repo")
    if out.get("project_status") and out["project_status"] != "active":
        f.append("project status: " + out["project_status"])
    if (out.get("months_since_release") or 0) > 18:
        f.append("no release in %s months" % int(out["months_since_release"]))
    if out["advisories"]:
        f.append("%d advisories on %s" % (len(out["advisories"]), out["version"]))
    lic = " ".join(out["licenses"])
    if not out["licenses"] or re.search(r"(?i)non-standard|unknown|none", lic):
        f.append("licence unclear: read it")
    elif COPYLEFT.search(lic):
        f.append("copyleft licence: " + lic)
    elif WEAK_COPYLEFT.search(lic):
        f.append("weak copyleft: " + lic)
    if (out.get("deps_transitive") or 0) > 25:
        f.append("%d transitive deps" % out["deps_transitive"])
    if out.get("scorecard_maintained") is not None and out["scorecard_maintained"] <= 2:
        f.append("Scorecard 'Maintained' %s/10" % out["scorecard_maintained"])
    if out.get("native"):
        f.append("native wheels only")
    if out.get("esm_only"):
        f.append("ESM only")
    return out


def human(n):
    if n is None:
        return "-"
    for unit, size in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= size:
            return "%.1f%s" % (n / size, unit)
    return str(n)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("specs", nargs="+", metavar="SPEC")
    ap.add_argument("--json", action="store_true", help="print JSON (one object per spec)")
    ap.add_argument("--github", action="store_true", help="also read archived / last push with `gh api` (needs gh)")
    args = ap.parse_args()
    for s in args.specs:
        parse_spec(s)  # fail fast on a bad spec
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(lambda s: facts(s, args.github), args.specs))
    if args.json:
        json.dump(dict(checked=NOW.date().isoformat(), packages=rows), sys.stdout, indent=1)
        print()
        return
    print("checked %s (registry data; re-run before relying on it)\n" % NOW.date().isoformat())
    head = ("package", "version", "released", "rel/12mo", "license", "dl/week", "stars", "score", "deps", "flags")
    print("%-34s %-12s %-10s %8s %-16s %8s %7s %5s %5s  %s" % head)
    for r in rows:
        if "error" in r:
            print("%-34s %s" % (r["spec"][:34], r["error"]))
            continue
        print("%-34s %-12s %-10s %8s %-16s %8s %7s %5s %5s  %s" % (
            r["spec"][:34], r["version"][:12], r.get("published") or "-", r.get("releases_12mo", "-"),
            (", ".join(r["licenses"]) or "-")[:16], human(r.get("downloads_week")), human(r.get("stars")),
            r.get("scorecard") if r.get("scorecard") is not None else "-",
            r.get("deps_transitive") if r.get("deps_transitive") is not None else "-",
            "; ".join(r["flags"]) or "ok"))
        extra = []
        for k in ("requires_python", "engines", "typed", "types", "dev_status", "unpacked_kb", "repo", "pushed_at"):
            if r.get(k) not in (None, "", False):
                extra.append("%s=%s" % (k, r[k]))
        if extra:
            print("%-34s %s" % ("", "  ".join(extra)))


if __name__ == "__main__":
    main()
