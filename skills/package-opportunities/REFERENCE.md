# Package opportunities: reference

## Evaluating a package

Run `pkg_facts.py` on every package you name, the current dependency included when a finding replaces it. Copy its numbers into the finding's `packages` entries with the `checked` date. Then read the package's docs for the version it reports and confirm that the API you will recommend exists and covers every case the custom code handles.

| Criterion | Where it comes from | Healthy | Red flag |
| --- | --- | --- | --- |
| Maturity | `first_release`, `releases_total`, `dev_status` (PyPI) | years of releases, a 1.x or stable line | pre-1.0 with breaking minors, "Alpha" or "Beta" status for core infrastructure |
| Maintenance | `published`, `releases_12mo`, `months_since_release`, `scorecard_maintained`, `pushed_at` and `archived` (`--github`) | releases or commits in the last year; issues answered | archived, deprecated, no release in 18 months **and** open bugs piling up |
| Adoption | `downloads_week`, `stars` | widely used in the ecosystem | a single maintainer for a critical path (note the bus factor) |
| Compatibility | `requires_python`, `engines`, `typed` / `types`, `esm_only`, `native` | supports the repo's runtime versions; typed; works on its platform | ESM-only in a CommonJS project; native wheels missing for the deploy target (Alpine, ARM, Lambda) |
| Footprint | `deps_transitive`, `unpacked_kb` | few transitive dependencies | dozens of transitive dependencies to replace a small module; a heavy client bundle |
| Security | `advisories`, `scorecard` | no open advisories on the version you recommend | open advisories; a history of supply-chain incidents |
| Licence | `licenses` | permissive (MIT, BSD, Apache-2.0, ISC) | copyleft (GPL, AGPL, LGPL in some setups), source-available (SSPL, BUSL, Elastic), "non-standard" or unknown. Flag it; don't decide it. |
| Performance | published benchmarks, or your own measurement | measured on the repo's data shape | a speed claim with no measurement |
| API fit | the package docs | covers every case the custom code handles, or the gap is small and named | needs so much glue that the custom code would barely shrink |

Low signals are prompts to look closer, not verdicts. A "finished" library can show a low Scorecard `Maintained` score and no recent release while being the right choice; say so in `fit`.

**Bundle size** matters only for code that ships to browsers. `pkg_facts.py` reports `unpacked_kb`, which overstates it. For a real number, look the package up on bundlephobia.com or pkg-size.dev. Never install it into the repo to measure.

**Benchmarks.** Only when a performance claim decides the priority: build a throwaway environment in `<scratch>` (never the repo's), tell the user first, run the old and new code on a data shape copied from the repo, and record the command and numbers in `estimate.performance`. Otherwise write "unmeasured" and what you expect.

## Rubrics

### Verdict

| Verdict | Meaning | Typical example |
| --- | --- | --- |
| `use-builtin` | The standard library, the language, the platform or the database already does it. No new dependency. | pytz to `zoneinfo`; ILIKE ranking to `pg_trgm`; a `groupBy` helper to `Object.groupBy` |
| `use-existing` | A package already in the lockfile does it. | retry loops to the tenacity that is already installed |
| `adopt` | Add a package that is not in the project yet. | a hand-rolled job table to procrastinate |
| `replace` | Swap a current dependency for a better-fit one. | moment to date-fns |
| `keep-custom` | The custom code is the better choice. Recorded so later runs skip it. | a 40-line status table |

### Custom code is the better choice when

- it is small (under about 50 code lines), stable (no fix commits in a year) and readable;
- it encodes domain rules no library models, and a library would only cover the generic part;
- the package would add a large dependency tree, a new service, or a runtime the project avoids, for little code;
- it is on a measured hot path and the generic solution is slower;
- a documented decision (ADR, `AGENTS.md`) chose it for reasons that still hold;
- the best candidate fails the health checks (abandoned, open advisories, a licence the project can't use).

### Impact

| Impact | Any one of |
| --- | --- |
| `high` | 300 or more net lines removed; a correctness, security or reliability gap closed, with evidence (fix commits, incidents, an edge case you showed failing); a measured speed-up of 2x or more on a hot path |
| `medium` | 80 to 300 net lines; a clear drop in branch points; a duplicate dependency removed; a maintenance-mode dependency left |
| `low` | under 80 lines; consistency only |

### Effort

| Effort | Meaning |
| --- | --- |
| `quick-win` | under an hour, isolated, one commit |
| `small` | one pull request, a day or less |
| `medium` | a few pull requests, up to a week |
| `large` | needs a staged migration, a data backfill, or coordination across teams |

### Risk

`low`, `medium` or `high`, plus what breaks if the premise is wrong: behaviour differences at the edges, data migrations, changes to public API or stored formats, new infrastructure.

### Confidence

| Confidence | Meaning |
| --- | --- |
| `high` | you read every location and confirmed in the docs that the API covers each case the code handles |
| `medium` | the main cases are covered; some edge cases are unverified (name them in `risks`) |
| `low` | a plausible lead that needs research; usually better as an unverified lead or a finding the user will mark Investigate |

### Priority

| Priority | Rule |
| --- | --- |
| `P1` | high or medium impact, low or medium risk, effort at most `medium`, confidence at least `medium`; or any security-sensitive custom code from the `auth` "Always P1" list, or money in floats |
| `P2` | worth doing: medium impact, or high impact with large effort or high risk |
| `P3` | opportunistic: low impact; do it when touching the code |

Within a priority, the page orders findings by value for effort: impact times confidence, divided by effort times risk.

### Counting lines

`linesRemoved` is the code lines (from `measure.py`) that the change deletes. `linesAdded` is the adapter, configuration, wrappers and migration code you will write, estimated honestly. Tests count on both sides only if the test files change. The page shows net lines (removed minus added). `branchesRemoved` is the measured branch points of the removed code minus your estimate for the new code.

## Findings schema

`findings.json` is one object. `triage.py check` enforces the required fields and enums.

```jsonc
{
  "schema": 1,
  "report": {
    "id": "2026-11-30-billing-api",        // required; lowercase slug; names the ledger files and the page's storage
    "title": "Billing API",                // required; the project's name. The page title becomes "<title> package triage"
    "repo": "acme/billing-api",
    "ref": "main@4f9c2e1",                 // branch@sha the analysis read
    "scope": "services/billing",
    "generated": "2026-11-30",
    "stack": ["Python 3.12", "FastAPI", "Postgres 16"],
    "summary": "2-4 sentences: what was mapped, the headline numbers, the biggest win.",
    "method": "What ran and how leads were verified.",
    "sourceUrl": "https://github.com/acme/billing-api/blob/4f9c2e1/{path}#L{start}-L{end}",  // optional; makes locations links
    "domains": [ { "key": "dates", "status": "opportunity", "note": "one line" } ],          // all 16 domains
    "unverifiedLeads": ["domain: what looked like a lead, and what it would take to confirm"],
    "previouslyDeclined": ["Title (declined YYYY-MM-DD): reason"]
  },
  "findings": [
    {
      "id": "recurrence-rrule",            // required; lowercase slug, 2-64 chars, stable across re-runs
      "title": "Expand recurring events with dateutil.rrule",
      "domain": "dates",                   // dates|data|storage|database|queues|validation|state|parsing|auth|networking|documents|search|testing|config|formatting|utilities
      "verdict": "use-existing",           // use-builtin|use-existing|adopt|replace|keep-custom
      "priority": "P1", "impact": "high", "effort": "small", "risk": "low", "confidence": "high",  // required unless keep-custom
      "summary": "One or two sentences.",
      "current": {
        "description": "How it works today, and why it was built this way if known.",
        "locations": [ { "path": "app/scheduling/recurrence.py", "lines": "14-262", "note": "expand()" } ],  // required
        "codeLines": 214, "branches": 58,  // from measure.py
        "dependencies": ["python-dateutil 4.0.0 (locked; used only for parser)"],
        "evidence": "the snippet or command output that proves it",
        "churn": "14 commits, 6 fixes"
      },
      "recommendation": {
        "approach": "The concrete change, naming the API.",   // required unless keep-custom
        "comparison": "How the current code compares: features, correctness, performance.",
        "packages": [
          {
            "name": "python-dateutil", "ecosystem": "pypi", "version": "4.0.0",
            "role": "recommended",           // recommended|alternative|rejected
            "api": "dateutil.rrule.rrulestr",
            "license": "BSD-3-Clause", "latestRelease": "2026-11-01", "releases12mo": 2,
            "downloadsWeek": 272471019, "stars": 2648, "scorecard": 4.4, "transitiveDeps": 1,
            "checked": "2026-11-30",         // license, latestRelease and checked are required on a recommended package for adopt and replace
            "flags": ["Scorecard 'Maintained' 1/10"],
            "fit": "Why it fits, or why not.", "pros": ["..."], "cons": ["..."]
          }
        ]
      },
      "estimate": {
        "linesRemoved": 196, "linesAdded": 28,                  // required unless keep-custom
        "filesTouched": 4, "branchesRemoved": 51, "depsAdded": 0, "depsRemoved": 0,
        "footprint": "No new dependency.",
        "complexity": "text", "performance": "text or 'Unmeasured. ...'", "reliability": "text", "maintenance": "text"
      },
      "migration": {
        "steps": ["..."], "risks": ["..."], "breakingChanges": ["..."], "tradeoffs": ["..."],
        "verification": "How parity is proven."
      },
      "rationale": "Why it is worth doing, or, for keep-custom, why the custom code wins."  // required for keep-custom
    }
  ]
}
```

Map `pkg_facts.py --json` fields to a package entry: `version`, `published` to `latestRelease`, `releases_12mo` to `releases12mo`, `licenses` joined to `license`, `downloads_week` to `downloadsWeek`, `stars`, `scorecard`, `deps_transitive` to `transitiveDeps`, `flags`, and the run's `checked` date.

Domain map statuses: `opportunity` (findings here), `partial` (some code is covered by a library, some is not; or a lead needs more evidence), `covered` (a library already owns it), `keep-custom` (custom code here is the right choice), `not-present` (the project doesn't do this).

`scripts/example-findings.json` is a complete, valid example.

## Publishing and reading decisions

**Artifact path (Claude Code).** Publish `<scratch>/board/triage.html` with the `Artifact` tool: `capabilities: {db: {}}`, an icon such as `checklist`, and a one-sentence description ("Package opportunities in <repo>, ready to triage"). Then run one `ArtifactData` `list` of the `triage` collection to confirm the store answers; it is empty until the user decides. Never seed decisions yourself.

Each decision is a document in `triage` whose id is the finding id:

```json
{ "status": "approve", "note": "Do it this sprint.", "updatedAt": "2026-11-30T11:00:00.000Z", "title": "Expand recurring events with dateutil.rrule" }
```

`status` is `approve`, `reject`, `investigate` or `addressed`. A rejection always has a `note`, which is the reason. To read the decisions, `ArtifactData` `list` on `triage`, write the result to `<scratch>/decisions.json`, and run `triage.py ledger`. It accepts a list of documents (`{id or path, data}`) or a map keyed by id.

A re-run that keeps finding ids stable can republish to the same artifact URL: earlier decisions stay attached to their ids, and findings that no longer exist simply drop out of the page.

**Local path (any agent).** Give the absolute path to `<scratch>/board/triage-local.html`. Decisions stay in that browser. The user copies them from the page's **Decisions (JSON)** box:

```json
{ "report": "2026-11-30-billing-api", "exported": "2026-11-30T12:00:00.000Z",
  "decisions": { "recurrence-rrule": { "title": "...", "status": "approve", "note": "", "updatedAt": "..." } } }
```

Save what they paste to `<scratch>/decisions.json` and run `triage.py ledger`.

The page's **Roadmap (Markdown)** box gives approved and to-investigate items in priority order, ready for a ticket or a doc.

## Ledger

The ledger lives in `.context/package-opportunities/`. Before writing there, confirm it is git-ignored:

```bash
git check-ignore -q .context/package-opportunities/probe.md && echo ignored || echo NOT-ignored
```

If it is not ignored, ask the user whether to add `.context/` to `.gitignore` (shared with the team) or to `.git/info/exclude` (this clone only). That is a repo change, so it waits for an answer. Meanwhile write the ledger to `<scratch>` and print the path.

`triage.py ledger` writes:

- `<report-id>.md`: approved items in order with their notes, the ones to investigate, rejections with their reasons, already-addressed items, untriaged items, and keep-custom findings.
- `<report-id>.json`: the findings with a `decisions` map, for the next run.

On the next run, read every `*.json` there first. A finding whose id, or whose locations and recommendation, match a rejected one is not raised again unless its premise changed (the code grew, a fix commit landed, the package fixed the reason it was rejected). List it under `previouslyDeclined` with the date and reason. Approved findings that were never implemented can be raised again with fresh numbers.

## Gotchas

- **Monorepos.** `scan.py` reads every manifest in scope and in the directories above it. Judge overlaps and bypassed dependencies per service, not across the whole repo: two services using different HTTP clients is a weaker lead than one service using two.
- **Go modules.** A new major version is a new module path (`.../v5`). If `pkg_facts.py` reports no recent release for `/v4`, check the next major path before calling the package unmaintained. `go.mod` lines marked `// indirect` are skipped by the scan.
- **Pre-releases.** `pkg_facts.py` reports the newest stable version unless you pin one (`pypi:httpx@1.0.0`). The `released` column is that version's date.
- **Rate limits.** pypistats.org rate-limits bursts. The script retries once; a missing download count is not a red flag.
- **Private packages.** Never pass the project's own internal package names to `pkg_facts.py`. They would be sent to public services, and they are not candidates anyway.
- **Native builds.** Packages with only platform wheels (polars, duckdb, bcrypt, pydantic-core) need wheels for the deploy target. Check Alpine (musl), ARM and serverless size limits.
- **ESM only.** An ESM-only package in a CommonJS project needs dynamic `import()` or a migration. Count that in effort.
- **"non-standard" licences.** deps.dev reports some licences as non-standard when the metadata is unusual. Read the LICENSE file before flagging it as a problem.
- **The page.** `triage.html` is a fragment for an artifact host, which adds the document skeleton. Open `triage-local.html` in a browser instead. Both embed the findings as JSON, so keep evidence snippets short: the page warns above 4 MB.
