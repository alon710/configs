# Domains: signals, candidates, and when custom code wins

Every domain below has the same four parts:

- **Signals**: what custom code looks like here. `scan.py` flags the cheap ones; read the code to confirm.
- **Replace with**: candidates per ecosystem, standard library and platform features first. These are starting points. Run `pkg_facts.py` on any package before you name it in a finding, and check its docs for the exact API.
- **Keep custom when**: the conditions under which the custom code is the better choice. Record these as `keep-custom` findings so later runs skip them.
- **Not a finding**: common false positives.

Port the detectors to the repo's language when the scan has none for it. A domain with no leads still gets a status in the domain map (`covered` or `not-present`) after a quick look at its dependencies and its largest files.

---

## Dates, time & calendars (`dates`)

**Signals.** Recurrence expansion (every N weeks, the second Tuesday, the last day of the month); month stepping with `monthrange`; business-day and holiday logic; fixed UTC offsets or `utcnow()`; millisecond arithmetic (`86400000`, `24 * 60 * 60 * 1000`); cron strings parsed by hand; many `strptime` formats tried in a loop; duration and "time ago" formatting.

**Replace with.**
- Python: `zoneinfo` and aware `datetime` (stdlib); `python-dateutil` (`rrule`, `rrulestr`, `relativedelta`, `parser`); `whenever` or `pendulum` for safer arithmetic; `holidays`; `croniter` or `cronsim`; `numpy.busday_count` when numpy is already there.
- JS/TS: `Temporal` where the runtime ships it, else `date-fns` with `date-fns-tz`, Luxon or Day.js; `rrule`; `date-holidays`; `cron-parser` or `croner`; `Intl.DateTimeFormat` and `Intl.RelativeTimeFormat` (builtin).
- Go: `time` with `AddDate` for calendar math; `teambition/rrule-go`; `robfig/cron/v3`; `rickar/cal/v2`. Rust: `jiff` or `chrono`; `rrule`.

**Keep custom when.** The calendar is the business's own (fiscal 4-4-5 or retail 4-5-4 weeks, store-specific opening rules) and no maintained library models it. Keep it, but check that it sits on a correct time-zone base.

**Not a finding.** `24 * time.Hour` or `timedelta(days=7)` used as a TTL or expiry; `.weekday()` used only for display.

---

## Data processing & calculations (`data`)

**Signals.** Group-by and aggregation built from dicts or `reduce`; percentiles, medians, moving averages written by hand; row loops over CSV, JSON or query results; `.iterrows()` or `.apply(lambda)` on dataframes; joins of two lists by key; pivots; money held in floats (see `formatting`).

**Replace with.**
- Python: `statistics`, `collections.Counter`, `itertools.groupby` (stdlib); vectorised pandas; polars (lazy, multi-core); duckdb (SQL over dataframes, Parquet and CSV); numpy.
- JS/TS: `Object.groupBy` and `Map.groupBy` (ES2024); `d3-array`; Arquero; DuckDB-WASM for large client-side data.
- Anywhere: push the work into the database (GROUP BY, window functions, materialised views) when the data already lives there.

**Keep custom when.** Datasets are small and on a request path, where importing a dataframe library costs more than the loop; the logic is a single streaming pass; the deployment has a size limit (pandas plus numpy is large for a serverless function).

**Not a finding.** A `defaultdict(list)` used once to build an index.

---

## Storage, caching & files (`storage`)

**Signals.** Dicts or Maps used as caches, with expiry checked by hand against `time.time()` or `Date.now()`; memoisation helpers; `pickle` or `shelve` files as state; `localStorage` wrappers with JSON parsing and versioning; one wrapper per object-storage provider; atomic-write and directory-walk helpers.

**Replace with.**
- Python: `functools.cache`, `lru_cache`, `cached_property` (stdlib); `cachetools` (TTL and LRU); `diskcache`; `aiocache`; the Redis client's own TTL; `fsspec` or `obstore` for several storage backends; `platformdirs`; `sqlite3` for local state.
- JS/TS: `lru-cache` or `quick-lru`; `keyv` or `unstorage` for several backends; `idb-keyval` in the browser; the framework's cache (Next.js data cache, TanStack Query); the state library's persist middleware.
- Go: `hashicorp/golang-lru/v2`, `ristretto`; `gocloud.dev/blob` for several backends.

**Keep custom when.** A short memo with no eviction need; cache invalidation tied to domain events that no library can know about (keep the logic, swap only the store).

**Not a finding.** A dict scoped to one function call.

---

## Database & ORM (`database`)

**Signals.** SQL built with f-strings, `+` or `Sprintf` around values; several access layers in one service (ORM plus raw driver plus a second ORM); hand-written pagination; `CREATE TABLE IF NOT EXISTS` in app code; home-made migration runners; connection and transaction helpers that re-implement the driver's pool.

**Replace with.**
- Python: SQLAlchemy 2 (Core or ORM) or SQLModel; Alembic; `psycopg` 3 with its pool; asyncpg; the Django ORM in Django apps; `aiosql` to keep hand-written SQL in files.
- JS/TS: Drizzle, Kysely or Prisma; drizzle-kit or Prisma Migrate; postgres.js or `pg` with tagged templates.
- Go: sqlc (type-safe code from SQL), sqlx, pgx; goose, golang-migrate or Atlas.

**Is the ORM itself the right fit?** Judge it on evidence, not taste: how many raw-SQL escape hatches exist and why; whether the queries the app needs (CTEs, window functions, upserts, JSON) are expressible; type safety of results; async support; migration tooling; and whether it is still maintained. Changing ORMs is expensive, so recommend it only when the current one causes repeated bugs or is abandoned. Otherwise consolidate onto the one the repo already uses most.

**Keep custom when.** Hand-tuned analytical SQL (keep it as SQL, perhaps with sqlc or aiosql); bulk loads that use `COPY`.

**Not a finding.** SQL strings with bound parameters (`%s`, `$1`, `?`). Only interpolated values are a problem.

---

## Queues, scheduling & workers (`queues`)

**Signals.** `while True` loops with `sleep`; job tables with `status`, `attempts`, `run_at`, `locked_by`; `FOR UPDATE SKIP LOCKED`; threads or `BackgroundTasks` for work that must not be lost; scheduler threads; a runbook step for "reset stuck jobs"; more than one scheduler in one service.

**Replace with.**
- Python: procrastinate (Postgres, no broker); Celery (broker); Dramatiq; RQ (Redis); arq or Taskiq (async); APScheduler for schedules; Temporal or Hatchet for durable workflows.
- JS/TS: BullMQ (Redis); pg-boss or graphile-worker (Postgres); Inngest or Trigger.dev (hosted).
- Go: River (Postgres); asynq (Redis).
- Platform: SQS, Cloud Tasks, Pub/Sub; platform cron (Kubernetes CronJob, Cloud Scheduler, Vercel cron) for single periodic tasks.

**Evaluate** delivery guarantees (at-least-once, so tasks must be idempotent), retries with backoff, recovery of jobs whose worker died, scheduling, visibility (an admin UI or queries), and the infrastructure it adds. A library that needs a new broker is a bigger change than one that uses the existing database.

**Keep custom when.** One periodic task that platform cron covers; in-process work whose loss on restart is acceptable; the existing Postgres queue already handles recovery and is well tested.

**Not a finding.** A thread pool used to fan out I/O inside one request.

---

## Validation & serialization (`validation`)

**Signals.** Chains of `isinstance` or `typeof` checks; `if "key" not in payload` and `.get()` chains followed by `raise ValueError`; `validate_*` functions that check shape; regexes for email, phone, URL or UUID; `to_dict` / `from_dict` written by hand; `json.dumps(default=...)` hooks; two validation libraries in one service.

**Replace with.**
- Python: Pydantic v2 (`model_validate_json`); msgspec (fast structs); attrs with cattrs; jsonschema; `email-validator`; `phonenumbers`.
- JS/TS: Zod, Valibot (small bundles) or ArkType; TypeBox with Ajv for JSON Schema; `validator` for string formats.
- Go: `go-playground/validator`. Rust: serde with `validator` or `garde`.

**Keep custom when.** The check is a business rule (stock available, account in good standing, cross-entity consistency). Schemas own shape; domain code owns rules.

**Not a finding.** `isinstance` used for dispatch on type.

---

## State management (`state`)

**Signals.** Data fetched in `useEffect` with loading, error and cache state kept by hand; a context-and-reducer store that grew into an app-wide store; components with many `useState` hooks; hand-written event emitters or subscribe/notify stores; status-transition tables with guards and side effects spread around.

**Replace with.**
- Server state: TanStack Query or SWR. This is usually the largest win in this domain: caching, deduplication, retries, refetch on focus and race handling.
- Client state: Zustand, Jotai, Redux Toolkit, nanostores, valtio.
- Forms: React Hook Form or TanStack Form. Complex flows: XState.
- Events: `EventTarget` (builtin), `mitt`. Backend state machines: `python-statemachine`, `transitions`, `looplab/fsm`.

**Keep custom when.** A small context holding one value; a transition table under about 50 lines with no guards or callbacks.

**Not a finding.** `useState` for local UI state such as an open/closed toggle.

---

## Parsing & data transformation (`parsing`)

**Signals.** Modules with many regexes; `split(",")` on CSV lines; HTML or XML handled with regex or `indexOf("<")`; query strings split on `&` and `=`; deep `.get().get().get()` chains; hand-written tokenizers and recursive-descent parsers; field-by-field mapper classes.

**Replace with.**
- Python: `csv`, `json`, `tomllib`, `urllib.parse`, `email`, `html.parser` (stdlib); BeautifulSoup, selectolax or lxml; lark, parsimonious or pyparsing for grammars; glom or jmespath for nested data; `ruamel.yaml`; Pydantic aliases and validators instead of mapper classes.
- JS/TS: `URL` and `URLSearchParams` (builtin); papaparse or csv-parse; cheerio, parse5 or linkedom; fast-xml-parser; peggy, chevrotain or ohm; `yaml`.
- Go: `encoding/csv`, `net/url`, `golang.org/x/net/html`; participle for grammars.

**Keep custom when.** A proprietary format with a small, stable grammar and good tests; a hot path where a generic parser is measurably slower.

**Not a finding.** A regex that checks one simple pattern; `split(",")` on a known header value such as a roles list.

---

## Authentication & authorization (`auth`)

**Signals.** SHA or MD5 near the word password; secrets compared with `==`; `random` used for tokens, OTPs or reset codes; JWTs decoded with base64 by hand or without checking the signature and algorithm; login, refresh and OAuth callback flows written from scratch; permission checks (`is_admin`, `has_role`) repeated across handlers; HMAC webhook verification by hand.

**Replace with.**
- Passwords: argon2-cffi, pwdlib or bcrypt (py); `@node-rs/argon2` or `bcrypt` (js); `golang.org/x/crypto/argon2` or `bcrypt` (go).
- Tokens and randomness: PyJWT, joserfc or Authlib; `jose` (js); `golang-jwt/jwt`; `secrets` (py stdlib), `crypto.randomUUID` and `crypto.getRandomValues` (builtin), `crypto/rand` (go).
- Flows: the framework's auth (Django auth, fastapi-users, Better Auth, Auth.js) or an identity provider when SSO or MFA is needed.
- Authorization: casbin, oso, Cerbos or OpenFGA; CASL (js); or the framework's permission system.
- Webhooks: Standard Webhooks or svix; the provider SDK's verifier (for example Stripe's `construct_event`).

**Always P1:** a fast hash for passwords, a non-constant-time comparison of secrets, non-cryptographic randomness for secrets, or a JWT accepted without verifying its signature and algorithm.

**Keep custom when.** Thin glue over an identity provider; authorization simple enough to read in one file (a few roles, no resource rules).

---

## Networking & API clients (`networking`)

**Signals.** Retry loops with `sleep(2 ** attempt)`; backoff without jitter; rate limiters and circuit breakers written by hand; one client class per vendor with hand-built URLs; two or more HTTP client libraries in one service; query strings concatenated by hand; requests without timeouts.

**Replace with.**
- Python: httpx (timeouts, transports, retries) or requests with urllib3 `Retry`; tenacity or stamina; aiolimiter, limits or pyrate-limiter; pybreaker or aiobreaker; official vendor SDKs; openapi-python-client for an OpenAPI spec.
- JS/TS: `fetch` (builtin on Node 18+) with `AbortSignal.timeout`; ky or ofetch (retries built in); p-retry; p-limit or bottleneck; opossum; openapi-typescript with openapi-fetch, or orval.
- Go: `hashicorp/go-retryablehttp`; `cenkalti/backoff` (check for a newer major module path such as `/v5`); `golang.org/x/time/rate`; `sony/gobreaker`; oapi-codegen.

**Keep custom when.** A single integration that needs no retries; a thin client for an API with no SDK or spec, where code generation would add more than it saves.

**Not a finding.** A retry around a database transaction for serialization failures, when the ORM has no helper for it.

---

## File & document processing (`documents`)

**Signals.** HTML for emails or reports built by string concatenation; shelling out to LibreOffice, wkhtmltopdf, ImageMagick or Ghostscript; file types decided by extension or hand-read magic bytes; two libraries for one format; XLSX or DOCX assembled by hand.

**Replace with.**
- Python: Jinja2; WeasyPrint, ReportLab or fpdf2 to write PDFs; pypdf or pdfplumber to read them (PyMuPDF is AGPL: flag its licence); openpyxl or XlsxWriter; python-docx; Pillow or pyvips; filetype or puremagic.
- JS/TS: React Email or MJML; pdf-lib, pdfmake or `@react-pdf/renderer`; Playwright or Puppeteer for HTML to PDF; ExcelJS; sharp; `file-type`; mammoth or `docx`.

**Keep custom when.** A command-line tool is genuinely the best converter (LibreOffice for DOCX to PDF, ffmpeg for media). Wrap it once, with timeouts and input limits.

**Gotcha.** The `xlsx` package on npm is an old SheetJS release with known advisories; SheetJS publishes newer builds from its own CDN. Check `pkg_facts.py` flags before you recommend it.

---

## Search & indexing (`search`)

**Signals.** `LIKE '%term%'` or `ILIKE`; MongoDB `$regex` searches; filtering lists in memory with `lower() in`; Levenshtein, `difflib`, TF-IDF or n-grams written by hand; more than one search engine.

**Replace with.**
- In the database: Postgres full-text search (`tsvector`, `websearch_to_tsquery`), `pg_trgm` for typo tolerance, `pgvector` for semantic search; SQLite FTS5; MongoDB text indexes or Atlas Search.
- Libraries: rapidfuzz (py); Fuse.js, MiniSearch or FlexSearch (js); tantivy.
- Services, when facets, relevance tuning or scale demand them: Meilisearch, Typesense, OpenSearch or Elasticsearch.

**Keep custom when.** A short static list.

---

## Testing & observability (`testing`)

**Signals.** `print` or `console.log` as application logging; custom logger classes; timing with `time.time() - start`; request or trace ids passed through function arguments; custom error reporters; tests that patch `datetime` or the HTTP client by hand; hand-written test-data builders; test databases set up with shell commands.

**Replace with.**
- Logging and telemetry: `logging` with structlog or loguru (py); pino (js); `log/slog` (go); OpenTelemetry for traces, metrics and log correlation; prometheus-client; the Sentry SDK.
- Tests: freezegun or time-machine; responses, respx, pytest-httpx or vcrpy; factory_boy or polyfactory; hypothesis; testcontainers or pytest-postgresql. JS: msw; fake timers in Vitest or Jest; fishery with `@faker-js/faker`; testcontainers-node.

**Keep custom when.** A thin logging configuration module; test builders that encode domain invariants.

**Not a finding.** `print` in CLI scripts whose output is the product.

---

## Configuration & CLI (`config`)

**Signals.** Environment variables read across many modules; booleans parsed from strings by hand; config loaders that merge files, environment and defaults; large argparse or `process.argv` CLIs; two config libraries.

**Replace with.** pydantic-settings, environs or dynaconf (py); `@t3-oss/env-core`, envalid or a Zod schema (js); caarlos0/env, koanf or viper (go). CLIs: Typer or Click; commander, citty or yargs; cobra.

**Keep custom when.** Small scripts with two or three settings.

---

## Money, units & text formatting (`formatting`)

**Signals.** Money in floats (`* 100`, `round(x, 2)`, `toFixed(2)`); currency symbols concatenated by hand; byte and unit conversions; pluralization with `+ "s"`; slugify and case helpers; phone formatting.

**Replace with.**
- Python: `decimal` (stdlib) or py-moneyed; Babel (numbers, currencies, plurals, dates); humanize; pint for unit math; python-slugify and Unidecode; phonenumbers.
- JS/TS: `Intl.NumberFormat`, `Intl.PluralRules`, `Intl.RelativeTimeFormat`, `Intl.ListFormat` (builtin); dinero.js or big.js; pretty-bytes; change-case; slugify; libphonenumber-js; ICU messages through FormatJS for translated text.

**Keep custom when.** Display rules that are part of the product's design system.

**Always P1:** money computed in binary floats where the result is charged, paid or reported.

---

## General utilities (`utilities`)

**Signals.** `chunk`, `flatten`, `deep_merge`, `debounce`, `groupBy`, `uuid`, `sleep` and similar helpers in a `utils` module.

**Replace with.**
- Python: `itertools.batched` (3.12+), `itertools.pairwise` (3.10+), `functools`, `copy.deepcopy`, `uuid` (stdlib); more-itertools or toolz.
- JS/TS: `structuredClone`, `Object.groupBy`, `Array.prototype.flat`, `toSorted`, `at`, `crypto.randomUUID`, `AbortSignal.timeout`, `Promise.withResolvers` (builtin); es-toolkit or remeda, or lodash if it is already a dependency.
- Go: `slices`, `maps` and `cmp` (Go 1.21+); samber/lo.

**Keep custom when.** A three-line helper used twice. Utilities alone rarely justify a new dependency: prefer the standard library, and group all utility findings into one.
