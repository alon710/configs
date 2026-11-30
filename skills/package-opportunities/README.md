# package-opportunities

Maps a codebase, domain by domain, for custom code that the standard library, a dependency you already have, or a mature package would replace with less code and fewer bugs. Each opportunity is weighed against keeping the custom code, with registry facts and measured lines, complexity and churn. You get an interactive triage board where you mark every finding Approve, Reject (with a reason), Investigate or Already addressed, and a ledger so rejected ideas don't come back.

[skills.sh](https://skills.sh/alon710/configs/package-opportunities) · [SKILL.md](./SKILL.md)

## Install

```bash
npx skills add alon710/configs -s package-opportunities -g
```

## When to use it

- "Are we reinventing the wheel anywhere?"
- "Which of our custom code should be a library?"
- "Find hand-rolled retries, caches, queues and date logic we could replace."
- "Is SQLAlchemy still the right fit here, or are we fighting it?"
- "Build vs buy review for `services/billing`."

## What it does

1. Picks a scope (the repo, or the service you're in) and reads the repo's own rules and architecture decisions, including the ones that explain why custom code exists.
2. Checks the ledger in `.context/package-opportunities/` so findings you rejected before stay rejected.
3. Runs a read-only scan: languages, runtimes and manifests; libraries that overlap (two HTTP clients in one service); dependencies that are installed while custom code beside them does their job; files grouped by domain; and regex detectors for 16 domains.
4. Reads the code behind every lead and maps each domain: opportunity, partly covered, covered by a library, keep custom, or not present.
5. Measures the custom code (code lines, branch points, git fix churn) and looks up every candidate package in public registries: releases, licence, downloads, advisories, dependency tree, OpenSSF Scorecard.
6. Writes each finding with its verdict (standard library, existing dependency, new package, swap a package, or keep custom), estimated lines removed, complexity, footprint, performance, reliability, migration steps, risks, breaking changes and priority.
7. Publishes the triage board and stops. Nothing is changed in the repo.
8. Reads your decisions back, writes the ledger and the approved roadmap, and offers to file tickets or start on the first item.

## The triage board

- A summary: opportunities by priority, net lines removed (and how many of those are approved so far), branch points removed, dependencies added and removed, and triage progress.
- "Address first": the top five open opportunities by priority and value for effort.
- Net lines removed per domain, and a domain map with a status and note for all 16 domains.
- Filters for domain, priority, impact, effort, verdict and triage status; search; sorting by recommended order, value for effort, lines removed, impact, effort, risk, domain or status; grouping by any of these.
- Each finding expands to the current code (with `file:line` links when the repo is on GitHub or GitLab), evidence, a package comparison table, impact estimates, migration plan and reasoning.
- Approve, Reject (a reason is required), Investigate and Already addressed on every finding, with an optional note.
- A Hand back panel: decisions as JSON, an approved roadmap in Markdown, and an import box.

In Claude Code the board is a private artifact, and decisions save to it so the agent can read them back. Elsewhere it is one HTML file that saves decisions in the browser, and you paste the exported JSON back to the agent.

## Works with

| Area | Supported |
| --- | --- |
| Languages | Python, JavaScript and TypeScript (including Vue, Svelte, Astro), Go; manifests and partial detectors for Rust, Ruby, PHP, Java, Kotlin, C# |
| Manifests | `pyproject.toml` (PEP 621, uv, poetry), `requirements*.txt`, `Pipfile`, `setup.cfg`, `package.json`, `go.mod` (direct requirements), `Cargo.toml`, `Gemfile`, `composer.json` |
| Package registries | PyPI, npm, Go modules, crates.io, Maven, NuGet, RubyGems, through deps.dev; download counts from npm and pypistats |
| Output | Claude Code: an artifact with saved decisions. Any agent: a self-contained HTML file. |

## Requirements

- Python 3.8 or later for the bundled scripts (standard library only). Python 3.11 or later parses `pyproject.toml` exactly; older versions fall back to a simpler parser.
- `git`, for churn numbers.
- Network access to deps.dev, api.npmjs.org, registry.npmjs.org, pypi.org and pypistats.org for package facts. Optional: `gh`, for archived status and last push.
- For the artifact: Claude Code's `Artifact` tool.

## Safety

- Read-only: it never edits code, installs packages, changes lockfiles or runs fixers. Package facts come from registry metadata.
- No package claim from memory: every version, licence and adoption number comes from a lookup in the same session, with its date.
- It never recommends a dependency for its own sake, prefers the standard library and what you already have, and records "keep custom" verdicts instead of dropping them.
- Only public candidate package names are sent to registries, never your private package names or code.
- Licences are flagged for you to decide, not decided.
- Before writing to `.context/`, it checks the directory is git-ignored, and asks before changing `.gitignore`.

## Files

| File | What it holds |
| --- | --- |
| `SKILL.md` | The three gates, the workflow, publishing, and the rules |
| `DOMAINS.md` | Per domain: signals of custom code, candidates per ecosystem, when custom code wins, false positives |
| `REFERENCE.md` | Evaluating a package, the rubrics, the findings schema, reading decisions back, the ledger, gotchas |
| `scripts/scan.py` | The read-only first-pass scan |
| `scripts/measure.py` | Code lines, branch points and git churn for `path:start-end` ranges |
| `scripts/pkg_facts.py` | Registry facts and red flags for candidate packages |
| `scripts/triage.py` | Validates findings, builds the board, and writes the ledger |
| `scripts/template.html` | The triage board |
| `scripts/example-findings.json` | A complete example input |
