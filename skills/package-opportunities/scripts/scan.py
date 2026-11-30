#!/usr/bin/env python3
"""First-pass scan for the package-opportunities skill.

Prints LEADS, not findings: read the source behind every lead before it becomes one.

Usage (run from the repo root):
  python3 <skill-dir>/scripts/scan.py                         # whole repo
  python3 <skill-dir>/scripts/scan.py services/api libs/core  # one or more scope paths
  python3 <skill-dir>/scripts/scan.py --domains dates,queues  # only some domains
  python3 <skill-dir>/scripts/scan.py --json scan.json        # also write machine-readable output

Sections:
  1. Stack: languages by file count, runtime versions, manifests.
  2. Dependencies: what each manifest declares, libraries that overlap (two packages for one job),
     and packages that are installed while custom code next to them does the same job.
  3. Custom code by name: files whose names say which domain they implement, largest first.
  4. Domain detectors: regex leads per domain (recurrence, retries, queues, validation, ...).
  5. Domain summary: where the leads cluster, to decide which domains to map first.

Read-only. Standard library only (Python 3.8+). Never installs, downloads or writes to the repo.
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import re
import sys
from collections import defaultdict

DOMAINS = [
    ("dates", "Dates, time & calendars"),
    ("data", "Data processing & calculations"),
    ("storage", "Storage, caching & files"),
    ("database", "Database & ORM"),
    ("queues", "Queues, scheduling & workers"),
    ("validation", "Validation & serialization"),
    ("state", "State management"),
    ("parsing", "Parsing & transformation"),
    ("auth", "Authentication & authorization"),
    ("networking", "Networking & API clients"),
    ("documents", "File & document processing"),
    ("search", "Search & indexing"),
    ("testing", "Testing & observability"),
    ("config", "Configuration & CLI"),
    ("formatting", "Money, units & text formatting"),
    ("utilities", "General utilities"),
]
DOMAIN_LABEL = dict(DOMAINS)

EXCLUDE_DIRS = {
    "node_modules", ".git", "dist", "build", "out", ".next", ".nuxt", ".svelte-kit", ".turbo", ".vercel",
    ".output", ".cache", "coverage", "vendor", "storybook-static", ".context", ".venv", "venv", "env",
    "__pycache__", ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "target", "_build",
    ".gradle", ".idea", ".vscode", "site-packages", "bower_components", ".terraform", ".serverless",
    ".aws-sam", "htmlcov", ".eggs", "Pods", "DerivedData",
}
GENERATED_RE = re.compile(
    r"(\.min\.js|\.d\.ts|\.map|_pb2(_grpc)?\.py|\.pb\.go|\.generated\.\w+|\.gen\.\w+|_generated\.\w+)$"
)
MIGRATION_RE = re.compile(r"(^|/)(migrations?|alembic/versions|db/migrate)/")
TEST_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs|testing|e2e|cypress|playwright|fixtures)/"
    r"|(^|/)(test_[^/]+\.py|[^/]+_test\.(py|go)|[^/]+\.(test|spec)\.[cm]?[jt]sx?|conftest\.py|[^/]+_spec\.rb|[^/]+Test\.(java|kt))$"
)
LANG_BY_EXT = {
    "py": "py",
    "ts": "js", "tsx": "js", "js": "js", "jsx": "js", "mjs": "js", "cjs": "js", "vue": "js", "svelte": "js", "astro": "js",
    "go": "go", "rb": "rb", "java": "jvm", "kt": "jvm", "scala": "jvm", "rs": "rs", "php": "php", "cs": "cs",
    "ex": "ex", "exs": "ex", "swift": "swift", "dart": "dart",
}
MAX_FILE_BYTES = 1_000_000

# ---------------------------------------------------------------------------------------------
# Detectors. Each one: id, domain, languages ("*" = every code file), regex, hint, and options:
#   also     the file must ALSO match this regex (lines reported are still the main pattern's)
#   min      report a file only when it has at least this many hits (default 1)
#   tests    True: scan test files only. Default: test files are skipped.
#   skip     regex on the path: files to leave out (for example migrations for DDL)
# Patterns run against whole files with re.MULTILINE. Keep every class bounded by \n.
# ---------------------------------------------------------------------------------------------
D = []


def det(id, domain, langs, pattern, hint, **opts):
    D.append(dict(id=id, domain=domain, langs=langs, pattern=pattern, hint=hint, **opts))


Q = "['\"]"

# --- dates ---
det("dates.recurrence-defs", "dates", "*",
    r"(?i)\b(def|function|func|fn)\s+\w*?(recur|occurrence|repeat_?every|next_?run|next_?occurrence|expand_?schedule|rrule)"
    r"|(?i)\b(const|let)\s+\w*(recur|occurrence|nextRun|nextOccurrence)\w*\s*=\s*(async\s*)?\(",
    "Custom recurrence. RFC 5545 RRULE: dateutil.rrule (py), rrule (js), teambition/rrule-go (go).")
det("dates.calendar-math", "dates", "py",
    r"\.(iso)?weekday\(\)|calendar\.monthrange\(|timedelta\(\s*weeks\s*=|\.replace\(\s*day\s*=",
    "Hand-rolled calendar math. dateutil.relativedelta / rrule, or pendulum / whenever.")
det("dates.calendar-math-js", "dates", "js",
    r"86_?400_?000|864e5|24\s*\*\s*60\s*\*\s*60\s*\*\s*1000|\.getDay\(\)|\.setDate\([^)\n]*getDate\(\)",
    "Millisecond date math. date-fns / Luxon / Day.js, or Temporal where the runtime has it.")
det("dates.calendar-math-go", "dates", "go",
    r"\.Weekday\(\)\s*(==|!=|<|>)|time\.(Saturday|Sunday)\b|days?\s*\*\s*24\s*\*\s*time\.Hour",
    "Weekday rules or 24h days (wrong across DST). rickar/cal for business days, AddDate for day math.")
det("dates.timezones", "dates", "py",
    r"timedelta\(\s*hours\s*=\s*[+-]?\d+\s*\)|\bpytz\b|datetime\.utcnow\(\)|utcfromtimestamp\(",
    "Fixed offsets, pytz or naive UTC. zoneinfo (stdlib, 3.9+) with aware datetimes.")
det("dates.timezones-js", "dates", "js",
    r"getTimezoneOffset\(\)|toISOString\(\)\.(split|slice|substring)\(",
    "Offsets and date strings by hand. date-fns-tz / Luxon / Intl.DateTimeFormat with timeZone.")
det("dates.parsing", "dates", "py", r"\bstrptime\(",
    "Many strptime formats in one place: dateutil.parser / dateparser / whenever.", min=3)
det("dates.business-days", "dates", "*",
    r"(?i)(holiday|business_?days?|working_?days?|workdays?|businessday)",
    "Business-day / holiday logic. holidays / workalendar / numpy.busday_* (py), date-holidays (js).", min=2)
det("dates.cron", "dates", "*",
    r"(?i)(parse_?cron|cron_?parser|cron_?match|next_?cron|cron_?next)",
    "Cron expressions by hand. croniter / cronsim (py), cron-parser / croner (js), robfig/cron (go).")

# --- data ---
det("data.aggregation-defs", "data", "*",
    r"(?i)\b(def|function|func)\s+\w*(group_?by|aggregate|pivot|percentile|median|moving_?average|rolling|histogram|std_?dev|variance|weighted_?av\w*|sum_?by|count_?by)\w*\s*\("
    r"|(?i)\b(const|let)\s+\w*(groupBy|aggregate|pivot|percentile|median|movingAverage|sumBy|countBy)\w*\s*=",
    "Hand-written aggregations. statistics (stdlib), pandas / polars / duckdb; Object.groupBy (js builtin).")
det("data.manual-groupby", "data", "py",
    r"defaultdict\(\s*(list|int|float)\s*\)|\.setdefault\([^,\n]+,\s*(\[\]|0|\{\})\s*\)",
    "Group-by built from dicts. itertools.groupby / collections.Counter, or a dataframe when it repeats.", min=3)
det("data.manual-groupby-js", "data", "js",
    r"acc\[[^\]\n]+\]\s*(\?\?|\|\|)=?\s*\[\]|\(\s*acc\[[^\]\n]+\]\s*\|\|\s*0\s*\)",
    "Group-by built in reduce(). Object.groupBy / Map.groupBy (builtin) or es-toolkit.")
det("data.dataframe-loops", "data", "py",
    r"\.iterrows\(\)|\.itertuples\(\)|\.apply\(\s*lambda|for\s+\w+\s+in\s+range\(\s*len\(\s*df",
    "Row loops over a dataframe. Vectorised pandas, polars expressions or duckdb SQL.")
det("data.row-loops", "data", "py",
    r"^\s*for\s+\w+\s+in\s+\w*(rows|records|items|lines|data|results)\w*\s*:",
    "Large row loops next to csv/json loading: a dataframe or duckdb may replace the whole module.",
    also=r"\bcsv\.(reader|DictReader)\(|json\.load\(|\.fetchall\(\)", min=4)

# --- storage ---
det("storage.dict-cache", "storage", "py",
    r"(?i)^\s*_?\w*cache\w*\s*(:\s*[\w\[\], |]+)?=\s*(\{\}|dict\(\)|OrderedDict\(\))",
    "Dict used as a cache. functools.cache / lru_cache (stdlib), cachetools (TTL), diskcache, redis.")
det("storage.map-cache", "storage", "js",
    r"(?i)\b(const|let|var)\s+\w*cache\w*\s*(:[^=\n]+)?=\s*(new\s+(Map|WeakMap)\b|\{\})",
    "Map used as a cache. lru-cache / quick-lru, or the framework's cache (Next.js cache, TanStack Query).")
det("storage.ttl", "storage", "*",
    r"(?i)(ttl|expir\w*|max_?age)\w*[^\n]*(time\.time\(\)|monotonic\(\)|Date\.now\(\)|time\.Now\(\))"
    r"|(?i)(time\.time\(\)|monotonic\(\)|Date\.now\(\)|time\.Now\(\))[^\n]*(ttl|expir|max_?age)",
    "Expiry checks by hand. cachetools.TTLCache, lru-cache's ttl, or the store's own TTL (redis EXPIRE).",
    also=r"(?i)cache")
det("storage.memo-defs", "storage", "*",
    r"(?i)\b(def|function|func)\s+\w*(memoi[sz]e|cached_?(get|fetch|call)|lru)\w*",
    "Memoisation helpers. functools.cache / cached_property; a small memoize is often fine to keep.")
det("storage.browser-storage", "storage", "js",
    r"(localStorage|sessionStorage)\.(getItem|setItem|removeItem)\(|indexedDB\.open\(",
    "Browser storage by hand. idb-keyval / localForage, or the state library's persist middleware.", min=2)
det("storage.persistence", "storage", "py",
    r"\bpickle\.(dump|load)s?\(|\bshelve\.open\(|\bjson\.dump\([^)\n]*open\(",
    "Ad-hoc state persistence in files. sqlite3 (stdlib), diskcache, or the app's database.")
det("storage.file-helpers", "storage", "*",
    r"(?i)\b(def|function|func)\s+\w*(atomic_?write|safe_?write|ensure_?dir|walk_?files|copy_?tree|zip_?dir|read_?chunks|upload_?file|download_?file)\w*",
    "File helpers. pathlib / shutil (stdlib), fsspec / smart_open for several storage backends.")
det("storage.object-storage", "storage", "*",
    r"(?i)boto3\.(client|resource)\(\s*['\"]s3|S3Client\(|generate_presigned_url|getSignedUrl|google\.cloud\s+import\s+storage|BlobServiceClient",
    "Object storage SDK calls. Several backends wrapped by hand: fsspec / obstore (py), unstorage (js).")

# --- database ---
det("database.sql-strings", "database", "py",
    r"(?i)\.(execute|executemany|fetch|fetchrow|fetchval|query)\(\s*f['\"]"
    r"|(?i)['\"]\s*(SELECT|INSERT|UPDATE|DELETE)\b[^'\"\n]*['\"]\s*(%|\+|\.format\()",
    "SQL built from strings. Query builder / ORM already in use, or bound parameters at least.")
det("database.sql-strings-js", "database", "js",
    r"(?i)(?<!sql)(?<!SQL)`\s*(SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b[^`]*\$\{",
    "SQL template strings with ${} interpolation. Tagged sql`` (drizzle, postgres.js, slonik) or Kysely.")
det("database.sql-strings-go", "database", "go",
    r"(?i)fmt\.Sprintf\(\s*\"(SELECT|INSERT|UPDATE|DELETE)",
    "SQL built with Sprintf. sqlc / squirrel / sqlx with bound parameters.")
det("database.access-layers", "database", "py",
    r"^\s*(import|from)\s+(sqlalchemy|sqlmodel|psycopg2?|asyncpg|aiopg|pymysql|mysql\.connector|sqlite3|peewee|tortoise|pony|databases|records|pymongo|motor|django\.db)\b",
    "Database access layers in use. Several in one service is a consolidation lead.")
det("database.access-layers-js", "database", "js",
    r"from\s+['\"](pg|postgres|mysql2?|better-sqlite3|sqlite3|mongodb|mongoose|@prisma/client|drizzle-orm[^'\"\n]*|kysely|knex|typeorm|sequelize|@neondatabase/serverless)['\"]",
    "Database access layers in use. Several in one app is a consolidation lead.")
det("database.pagination", "database", "*",
    r"(?i)\b(def|function|func)\s+\w*paginat\w*|(?i)offset\s*=\s*\(\s*page\s*-\s*1\s*\)",
    "Pagination by hand. The ORM's own, fastapi-pagination, keyset pagination helpers.")
det("database.ddl-in-code", "database", "*",
    r"(?i)CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS|(?i)ALTER\s+TABLE\s+\w+\s+ADD\s+COLUMN",
    "Schema changes from app code. Alembic / drizzle-kit / Prisma Migrate / goose / Atlas.",
    skip=r"(?i)migrat")
det("database.connection-helpers", "database", "*",
    r"(?i)\b(def|function|func)\s+\w*(get_?conn(ection)?|connection_?pool|get_?db|db_?session|with_?transaction|run_?in_?transaction)\w*",
    "Connection and transaction helpers. The driver's pool and the ORM's session/transaction scope.")

# --- queues ---
det("queues.polling-loops", "queues", "py", r"^\s*while\s+(True|not\s+[\w.]*(stop|shutdown|exit)\w*)\s*:",
    "Polling loop. A task queue (Celery, Dramatiq, arq, Taskiq, procrastinate) or APScheduler.",
    also=r"\bsleep\(")
det("queues.polling-loops-js", "queues", "js", r"while\s*\(\s*(true|!\s*[\w.]+)\s*\)",
    "Polling loop. BullMQ / pg-boss / graphile-worker, or the platform's queue or cron.",
    also=r"setTimeout|sleep\(|delay\(")
det("queues.polling-loops-go", "queues", "go", r"^\s*for\s*\{",
    "Polling loop. asynq / River / a ticker with context cancellation.", also=r"time\.Sleep|time\.NewTicker")
det("queues.in-process", "queues", "py",
    r"threading\.Thread\(|multiprocessing\.Process\(|queue\.Queue\(|asyncio\.Queue\(|BackgroundTasks\b",
    "In-process background work: lost on restart, no retries or visibility. A task queue if that matters.")
det("queues.in-process-js", "queues", "js", r"new\s+Worker\(|setInterval\(|worker_threads|waitUntil\(",
    "In-process background work. A job queue if work must survive restarts.")
det("queues.job-tables", "queues", "*",
    r"(?i)status\w*\s*(==|=|:)\s*['\"](pending|queued|processing|in_progress|running|failed|retrying|scheduled)['\"]",
    "Job status column handled by hand. procrastinate / pg-boss / River / graphile-worker use the DB for you.",
    also=r"(?i)(retry|attempt|retries|next_run|run_at|scheduled_at|locked_?(at|by|until))", min=2)
det("queues.skip-locked", "queues", "*", r"(?i)FOR\s+UPDATE\s+SKIP\s+LOCKED",
    "A Postgres-backed queue by hand. procrastinate (py), pg-boss / graphile-worker (js), River (go).")
det("queues.job-defs", "queues", "*",
    r"(?i)\b(def|function|func|class)\s+\w*(enqueue|dequeue|job_?queue|task_?queue|worker_?loop|process_?(jobs|queue|tasks)|retry_?failed|reschedul|dispatch_?jobs|scheduler)\w*",
    "Queue and scheduler code by hand.")
det("queues.schedulers", "queues", "*",
    r"schedule\.every\(|BackgroundScheduler\(|AsyncIOScheduler\(|sched\.scheduler\(|cron\.schedule\(|new\s+CronJob\(|@Cron\(|@celery\.task|@app\.task|@shared_task|@dramatiq\.actor|@huey\.\w+task",
    "Schedulers and task frameworks in use. More than one per service is a consolidation lead.")

# --- validation ---
det("validation.isinstance-chains", "validation", "py",
    r"isinstance\(\s*[\w.\[\]'\"]+\s*,\s*\(?\s*(str|int|float|dict|list|bool)\b",
    "Type checks by hand. Pydantic / msgspec / attrs+cattrs models at the boundary.", min=5)
det("validation.key-checks", "validation", "py",
    r"if\s+(not\s+)?['\"]\w+['\"]\s+(not\s+)?in\s+\w+|if\s+not\s+\w+\.get\(\s*['\"]\w+['\"]\s*\)\s*:|raise\s+(ValueError|TypeError|ValidationError)\(",
    "Payload checks by hand. A schema (Pydantic, msgspec, jsonschema) states them once.", min=5)
det("validation.typeof-checks", "validation", "js",
    r"typeof\s+[\w.?]+\s*[!=]==?\s*['\"](string|number|object|boolean|undefined)['\"]|Array\.isArray\(",
    "Type checks by hand. Zod / Valibot / ArkType at the boundary.", min=5)
det("validation.validator-defs", "validation", "*",
    r"(?i)\b(def|function|func)\s+_?(validate|is_?valid|ensure_?valid|check_?valid)\w*\s*\(|(?i)\b(const|let)\s+(validate|isValid)\w*\s*=",
    "Validator functions. Fold into a schema when they check shape; keep when they check business rules.", min=3)
det("validation.regex-validators", "validation", "*",
    r"(?i)(email|phone|url|uuid|zip|postal|iban|vat|ip_?addr(ess)?)_?(re|regex|regexp|pattern)\b",
    "Format checks by regex. email-validator, phonenumbers / libphonenumber-js, validator.js, schema formats.")
det("validation.serialization", "validation", "py",
    r"\bdef\s+(to_dict|as_dict|to_json|serialize|from_dict|from_json|deserialize|to_api|from_api)\s*\(|json\.dumps\([^)\n]*default\s*=",
    "Hand-written (de)serialisation. Pydantic model_dump / msgspec / dataclasses.asdict / cattrs.")
det("validation.serialization-js", "validation", "js",
    r"\btoJSON\s*\(\s*\)\s*\{|(?i)\bfunction\s+(serialize|deserialize|toDto|fromDto)\w*",
    "Hand-written (de)serialisation. A schema's parse/encode (Zod codecs, superjson for rich types).")

# --- state ---
det("state.contexts", "state", "js", r"createContext\(|useReducer\(",
    "Context + reducer stores. Zustand / Jotai / Redux Toolkit when they grow; fine while small.")
det("state.fetch-in-effect", "state", "js", r"useEffect\(",
    "Server state fetched in effects. TanStack Query / SWR handle caching, dedupe, retries and races.",
    also=r"fetch\(|axios\.|\bky\.|\$fetch\(")
det("state.many-usestate", "state", "js", r"useState\(",
    "Many useState hooks in one component. A reducer or store, or a form library (React Hook Form).", min=8)
det("state.emitters", "state", "*",
    r"(?i)\bclass\s+\w*(EventEmitter|Emitter|EventBus|PubSub|Observable|Signal)\b|(?i)\b(def|function)\s+(subscribe|unsubscribe|emit|publish|on_event|add_listener)\s*\(",
    "Event bus by hand. mitt / nanoevents / EventTarget (builtin), blinker (py).")
det("state.stores", "state", "js",
    r"(?i)\bfunction\s+create\w*Store\b|(?i)\blisteners\s*=\s*new\s+Set\(|(?i)\bconst\s+listeners\s*=\s*\[\]",
    "Store by hand. Zustand / nanostores / valtio.")
det("state.state-machines", "state", "*",
    r"(?i)\b(TRANSITIONS|ALLOWED_TRANSITIONS|VALID_TRANSITIONS|STATE_TRANSITIONS|next_?states?|allowed_?states)\b\s*[:=]|(?i)\b(def|function)\s+\w*(can_?transition|transition_?to)\w*",
    "State machine by hand. python-statemachine / transitions, XState, looplab/fsm. Keep when it is a small table.")

# --- parsing ---
det("parsing.regex-heavy", "parsing", "py", r"\bre\.(compile|match|search|findall|finditer|sub|split|fullmatch)\(",
    "Regex-heavy module: likely a hand-written parser. A real parser (lark, parsimonious, pyparsing) or format library.", min=8)
det("parsing.regex-heavy-js", "parsing", "js",
    r"new\s+RegExp\(|\.(match|matchAll|replace|replaceAll|split|test|exec)\(\s*/",
    "Regex-heavy module: likely a hand-written parser. peggy / chevrotain / ohm, or a format library.", min=8)
det("parsing.regex-heavy-go", "parsing", "go", r"regexp\.(MustCompile|Compile)\(",
    "Regex-heavy module: likely a hand-written parser.", min=6)
det("parsing.manual-csv", "parsing", "*",
    r"\.split\(\s*['\"](,|;|\\t|\|)['\"]\s*\)|strings\.Split\([^,\n]+,\s*\"(,|;|\\t)\"\)",
    "Delimited data split by hand: breaks on quoted fields. csv (stdlib), papaparse / csv-parse, encoding/csv.",
    also=r"(?i)\b(csv|tsv)\b|\.csv['\"]|DictReader|delimiter")
det("parsing.manual-markup", "parsing", "*",
    r"(?i)re\.\w+\(\s*r?['\"][^'\"\n]*</?[a-z]|(?i)\.(find|index|indexOf|split|includes)\(\s*['\"]</?[a-z]",
    "HTML/XML handled with string search or regex. BeautifulSoup / selectolax / lxml, cheerio / parse5 / fast-xml-parser.")
det("parsing.manual-querystring", "parsing", "*", r"\.split\(\s*['\"](&|\?|=)['\"]\s*\)",
    "URLs or query strings split by hand. urllib.parse (stdlib), URL / URLSearchParams (builtin), net/url.")
det("parsing.deep-get", "parsing", "py",
    r"\.get\([^()\n]*\)\.get\([^()\n]*\)\.get\(|(?i)\bdef\s+(deep_?get|get_?path|get_?nested|dig|safe_?get)\b",
    "Nested lookups by hand. glom / jmespath, or a typed model of the payload.")
det("parsing.parser-defs", "parsing", "*",
    r"(?i)\bclass\s+\w*(Parser|Lexer|Tokeni[sz]er|Grammar)\b|(?i)\b(def|function|func)\s+(tokeni[sz]e|lex|parse_\w+)\s*\(",
    "Parsers by hand. Check whether the format has a standard library or a maintained parser.")
det("parsing.transform-defs", "parsing", "*",
    r"(?i)\bclass\s+\w*(Transformer|Mapper|Converter|Normali[sz]er)\b|(?i)\b(def|function|func)\s+(transform|map|convert|normali[sz]e)_\w+\s*\(",
    "Mapping and transformation code. A schema with aliases/validators often replaces field-by-field mapping.", min=3)

# --- auth ---
det("auth.password-hashing", "auth", "*",
    r"(?i)hashlib\.(md5|sha1|sha224|sha256|sha512)\b|createHash\(\s*['\"](md5|sha1|sha256|sha512)['\"]\)|md5\.New\(|sha256\.Sum256",
    "Fast hashes near passwords or secrets. argon2-cffi / bcrypt / pwdlib, @node-rs/argon2, x/crypto/argon2.",
    also=r"(?i)(password|passwd|pwd|salt)")
det("auth.jwt-by-hand", "auth", "*",
    r"(?i)urlsafe_b64(en|de)code|base64url|Buffer\.from\([^)\n]*['\"]base64url?['\"]\)|\batob\(",
    "Token encoding by hand. PyJWT / joserfc / authlib, jose (js), golang-jwt.", also=r"(?i)\b(jwt|bearer|id_token)\b")
det("auth.weak-randomness", "auth", "*",
    r"(?i)\brandom\.(choice|choices|randint|random|sample)\(|Math\.random\(\)|math/rand",
    "Non-crypto randomness near tokens or codes. secrets (stdlib), crypto.randomUUID / getRandomValues, crypto/rand.",
    also=r"(?i)(token|otp|secret|password|nonce|reset_?code|api_?key|invite_?code)")
det("auth.permission-checks", "auth", "*",
    r"(?i)\b(is_?admin|has_?role|has_?permission|check_?permission|require_?role|is_?owner|can_?(edit|view|delete|access|manage))\s*\(",
    "Permission checks spread across code. A policy layer (casbin, oso, cerbos, OpenFGA, CASL) or the framework's.", min=2)
det("auth.custom-auth-defs", "auth", "*",
    r"(?i)\b(def|function|func)\s+\w*(verify_?token|decode_?token|create_?token|issue_?token|refresh_?token|hash_?password|verify_?password|check_?password|authenticate|oauth_?callback)\w*\s*\(",
    "Authentication flows by hand. Authlib / fastapi-users / Better Auth / Auth.js / the IdP's SDK.")
det("auth.session-cookies", "auth", "*",
    r"(?i)set_cookie\(|Set-Cookie|document\.cookie|res\.cookie\(|cookies\(\)\.set\(",
    "Session cookies handled by hand. The auth library's session handling.", also=r"(?i)(session|token|auth)")
det("auth.hmac", "auth", "*",
    r"(?i)hmac\.(new|compare_digest|digest)\(|createHmac\(|hmac\.New\(",
    "Signatures by hand (often webhooks). Standard Webhooks / svix, or the provider SDK's verify helper.")

# --- networking ---
det("networking.retry-loops", "networking", "*",
    r"(?i)for\s+\w*(retr|attempt|tries)\w*\s+in\s+range\(|(?i)for\s+\w+\s+in\s+range\([^)\n]*(retr|attempt|tries)"
    r"|(?i)for\s*\(\s*let\s+\w*(attempt|retr|tries)\w*\s*="
    r"|(?i)\b(max_?)?(retries|attempts?|tries|retry_?count)\s*(\+=|-=|\+\+|--|<=?|>=?)"
    r"|(?i)while\s*\(?[^:{\n]*(retr|attempt)\w*\s*(<|>|!=)",
    "Retry loops by hand. tenacity / stamina, p-retry, cenkalti/backoff; or the HTTP client's retry transport.")
det("networking.backoff", "networking", "*",
    r"(?i)\*\*\s*(attempt|retry|retries|tries)\b|(?i)backoff\w*\s*\*=?\s*2\b|(?i)2\s*\*\*\s*\w*(attempt|retr)|(?i)Math\.pow\(\s*2\s*,\s*\w*(attempt|retr)",
    "Exponential backoff by hand. The retry library's wait strategies, with jitter.")
det("networking.rate-limits", "networking", "*",
    r"(?i)\b(class|def|function|func)\s+\w*(rate_?limit|throttl|token_?bucket|leaky_?bucket|limiter|circuit_?breaker)\w*",
    "Rate limiting or circuit breaking by hand. limits / aiolimiter / pyrate-limiter, bottleneck / p-limit, x/time/rate.")
det("networking.client-classes", "networking", "*",
    r"\bclass\s+\w+(Client|Api|API|SDK|Gateway|Connector)\b",
    "Hand-written API clients. Check for an official SDK or an OpenAPI spec to generate from.")
det("networking.http-libs", "networking", "py",
    r"^\s*(import|from)\s+(requests|httpx|aiohttp|urllib3|urllib\.request|http\.client|pycurl|treq)\b",
    "HTTP clients in use. More than one per service is a consolidation lead.")
det("networking.http-libs-js", "networking", "js",
    r"from\s+['\"](axios|node-fetch|got|ky|undici|superagent|ofetch|cross-fetch|isomorphic-fetch|request)['\"]|require\(\s*['\"](axios|node-fetch|got|request|superagent)['\"]\s*\)",
    "HTTP clients in use. fetch is built in on Node 18+; more than one client is a consolidation lead.")
det("networking.url-building", "networking", "*",
    r"['\"`]https?://[^'\"`\n]*[?&]\w+=[^'\"`\n]*(\{|\$\{)|['\"]\?\w+=['\"]\s*\+",
    "Query strings concatenated by hand. The client's params= / URLSearchParams handle encoding.")

# --- documents ---
det("documents.libs", "documents", "py",
    r"^\s*(import|from)\s+(reportlab|fpdf|weasyprint|pdfkit|xhtml2pdf|pypdf|PyPDF2|pdfminer|pdfplumber|fitz|pymupdf|camelot|tabula|openpyxl|xlsxwriter|xlrd|xlwt|pyexcel|docx|pptx|PIL|wand|cv2|markdown|mistune|jinja2|mako|chevron|pdf2image|pytesseract)\b",
    "Document libraries in use. Two libraries for one job (two PDF writers) is a consolidation lead.")
det("documents.libs-js", "documents", "js",
    r"from\s+['\"](pdfkit|pdf-lib|jspdf|pdfmake|pdfjs-dist|@react-pdf/renderer|puppeteer|playwright|exceljs|xlsx|sharp|jimp|docx|mammoth|marked|markdown-it|handlebars|ejs|mustache|nunjucks)['\"]",
    "Document libraries in use. Two libraries for one job is a consolidation lead.")
det("documents.shell-converters", "documents", "*",
    r"(?i)(subprocess\.\w+|execFile|execSync|exec|spawnSync|spawn|os\.system|exec\.Command)\([^)\n]*(soffice|libreoffice|unoconv|wkhtmltopdf|pdftotext|pdftoppm|ghostscript|\bgs\b|magick|convert|pandoc|ffmpeg|tesseract|qpdf)",
    "Shelling out to converters. Check for a library or a maintained wrapper; keep when the binary is the best tool.")
det("documents.html-strings", "documents", "*",
    r"(?i)f['\"]{1,3}\s*<(html|div|table|tr|td|p|span|h\d|ul|li|body)\b|(?i)['\"]<(table|tr|td|div|p|li|span)\b[^'\"\n]*['\"]\s*(\+|%|\.format)|(?i)(\+=|append\()\s*f?['\"]<(tr|td|li)",
    "HTML built by string concatenation (emails, reports). Jinja2 / React Email / MJML; escaping comes free.")
det("documents.file-types", "documents", "*",
    r"(?i)startswith\(\s*b['\"](%PDF|\\x89PNG|PK|\\xff\\xd8)|\\x89PNG|%PDF-|(?i)\b(mime_?type_?(from|map|for)|guess_?(mime|extension))\w*",
    "File type sniffing by hand. filetype / puremagic / python-magic, file-type (js).")
det("documents.extension-checks", "documents", "*",
    r"(?i)\.(endswith|endsWith)\(\s*['\"]\.(pdf|png|jpe?g|gif|csv|xlsx?|docx?|zip|json|xml)['\"]",
    "File types decided by extension. Sniff content when the input is untrusted.", min=3)

# --- search ---
det("search.like-queries", "search", "*",
    r"\bI?LIKE\s+['\"%]|\bI?LIKE\s+(\?|%s|\$\d)|__icontains|\.ilike\(|\$regex",
    "Substring search in SQL. Postgres full text / pg_trgm, SQLite FTS5, or a search engine at scale.")
det("search.in-memory", "search", "*",
    r"(?i)\.lower\(\)\s+in\s+[\w.]+\.lower\(\)|(?i)\.toLowerCase\(\)\.includes\(",
    "In-memory search by hand. rapidfuzz (py), Fuse.js / MiniSearch (js).", min=2)
det("search.algorithms", "search", "*",
    r"(?i)(levenshtein|damerau|jaro_?winkler|soundex|metaphone|ngram|trigram|bm25|tf_?idf|inverted_?index|cosine_?similarity|SequenceMatcher|get_close_matches)",
    "Search or similarity algorithms by hand. rapidfuzz, pg_trgm, tantivy, pgvector, Meilisearch / Typesense.")
det("search.engines", "search", "*",
    r"(?i)\b(elasticsearch|opensearch|meilisearch|typesense|algolia|solr|whoosh|tantivy|lunr|flexsearch|minisearch|fuse\.js|pgvector|to_tsvector|ts_rank|websearch_to_tsquery|fts5)\b",
    "Search engines and indexes in use.")

# --- testing & observability ---
det("testing.print-logging", "testing", "py", r"^\s*print\(",
    "print() in application code. logging / structlog / loguru with levels and context.", min=3)
det("testing.console-logging", "testing", "js", r"\bconsole\.(log|error|warn|info|debug)\(",
    "console.* in application code. pino / consola, or the platform logger.", min=5)
det("testing.logger-defs", "testing", "*",
    r"(?i)\bclass\s+\w*Logger\b|(?i)\b(def|function|func)\s+(setup_?logging|get_?logger|configure_?logging|create_?logger)\s*\(",
    "Logging setup by hand. structlog / loguru, pino; keep a thin config module.")
det("testing.manual-timing", "testing", "*",
    r"(?i)(time\.(time|perf_counter|monotonic)\(\)|Date\.now\(\)|performance\.now\(\))\s*-\s*\w*start|(?i)time\.Since\(\s*\w*start",
    "Timing by hand. OpenTelemetry spans and metrics, prometheus-client histograms.")
det("testing.correlation-ids", "testing", "*",
    r"(?i)\b(request_?id|correlation_?id|trace_?id|x-request-id)\b",
    "Request/trace ids passed by hand. OpenTelemetry context propagation, asgi-correlation-id.", min=3)
det("testing.error-reporting", "testing", "*",
    r"(?i)traceback\.format_exc\(\)|(?i)\b(def|function|func)\s+\w*(report|notify|send)_?(error|exception|alert)\w*",
    "Error reporting by hand. Sentry SDK or the APM's integration.")
det("testing.time-mocks", "testing", "*",
    r"(?i)mock\.patch\(\s*['\"][\w.]*(datetime|time\.time|utcnow|now)\b|(?i)monkeypatch\.setattr\([^)\n]*(datetime|time\b)",
    "Clock mocked by hand. freezegun / time-machine (py); fake timers in jest / vitest.", tests=True)
det("testing.http-mocks", "testing", "*",
    r"(?i)mock\.patch\(\s*['\"][\w.]*(requests|httpx|aiohttp|urlopen|session)\.\w+|(?i)jest\.mock\(\s*['\"](axios|node-fetch|got)['\"]|(global|globalThis)\.fetch\s*=|vi\.spyOn\(\s*(global|globalThis|window)\s*,\s*['\"]fetch['\"]",
    "HTTP mocked by patching. responses / respx / pytest-httpx (py), msw (js).", tests=True)
det("testing.factories", "testing", "*",
    r"(?i)\bdef\s+(make|create|build|fake|random)_\w+\s*\(|\bfunction\s+(make|create|build)[A-Z]\w*\s*\(",
    "Test data builders by hand. factory_boy / polyfactory (py), fishery + @faker-js/faker (js).", tests=True, min=3)
det("testing.db-setup", "testing", "*",
    r"(?i)CREATE\s+TABLE|DROP\s+TABLE|TRUNCATE\s|docker\s+run|subprocess\.\w+\([^)\n]*docker",
    "Test databases set up by hand. testcontainers, pytest-postgresql, or transactional fixtures.", tests=True)

# --- config ---
det("config.env-reads", "config", "*",
    r"os\.(environ\.get|getenv)\(|os\.environ\[|process\.env\.[A-Z_]+|import\.meta\.env\.\w+|os\.Getenv\(",
    "Environment read in many places. One typed settings object: pydantic-settings, t3-env / envalid, caarlos0/env.", min=3)
det("config.bool-parsing", "config", "*",
    r"(?i)\.lower\(\)\s+in\s+\(\s*['\"](true|1|yes)|(?i)===?\s*['\"]true['\"]|\bstrtobool\b|(?i)\b(def|function)\s+(str_?to_?bool|parse_?bool|to_?bool)\b",
    "Booleans parsed from strings by hand. The settings library coerces types.")
det("config.argv", "config", "*",
    r"sys\.argv\[|argparse\.ArgumentParser\(|process\.argv\.(slice|\[)|flag\.(String|Int|Bool)\(",
    "CLI parsing. Typer / Click, commander / citty, cobra when the CLI has subcommands.")
det("config.loader-defs", "config", "*",
    r"(?i)\b(def|function|func)\s+(load|read|get|parse)_?(config(uration)?|settings|conf|env)(_\w*)?\s*\(",
    "Config loaders by hand. pydantic-settings / dynaconf, c12 / cosmiconfig, viper / koanf.")

# --- formatting ---
det("formatting.float-money", "formatting", "*",
    r"(?i)(price|amount|total|cost|balance|fee|tax|subtotal)\w*\s*[*/]\s*100\b"
    r"|(?i)round\(\s*\w*(price|amount|total|cost)\w*\s*,\s*2\s*\)|(?i)(price|amount|total|cost)\w*\.toFixed\(\s*2\s*\)"
    r"|(?i)float\(\s*\w*(price|amount|total|cost)",
    "Money in floats. decimal.Decimal (stdlib) / py-moneyed, dinero.js / big.js; integer minor units.")
det("formatting.currency-strings", "formatting", "*",
    r"['\"](\$|€|£|₪|¥)['\"]\s*\+|f['\"][^'\"\n]*(€|£|₪)\{|:,\.2f|['\"]%\.2f['\"]",
    "Currency formatted by hand. babel.numbers.format_currency, Intl.NumberFormat (builtin).")
det("formatting.units", "formatting", "*",
    r"/\s*1024(\.0)?\b|\*\s*1024\s*\*\s*1024|(?i)\b(def|function)\s+(human_?size|format_?bytes|sizeof_fmt|humanFileSize|prettyBytes)",
    "Units and sizes by hand. humanize / pint (py), pretty-bytes (js).")
det("formatting.plurals", "formatting", "*",
    r"\+\s*\(\s*\w+\s*(===?|!==?)\s*1\s*\?\s*['\"]{2}\s*:\s*['\"]s['\"]|['\"]s['\"]\s+if\s+\w+\s*!=\s*1|(?i)\b(def|function)\s+plurali[sz]e",
    "Plurals by hand. Intl.PluralRules (builtin), inflect / babel; ICU messages for translated text.")
det("formatting.case-and-slugs", "formatting", "*",
    r"(?i)\b(def|function|func)\s+(slugify|to_?slug|camel_?to_?snake|snake_?to_?camel|to_?camel_?case|to_?snake_?case|to_?kebab\w*|title_?case|strip_?accents|remove_?accents)\w*",
    "String case and slug helpers. python-slugify / unidecode, change-case / slugify.")
det("formatting.phone", "formatting", "*",
    r"(?i)\b(def|function)\s+\w*(format|normali[sz]e|validate|clean|parse)_?phone\w*",
    "Phone numbers by hand. phonenumbers (py), libphonenumber-js.")

# --- utilities ---
det("utilities.py-helpers", "utilities", "py",
    r"\bdef\s+(chunks?|chunked|batch(ed|es)?|grouper|flatten|pairwise|window(ed)?|unique(_everseen)?|dedupe|partition|deep_?(merge|update|copy)|merge_?dicts|retry|memoize|str_?to_?bool|utcnow|now_utc)\s*\(",
    "Generic helpers. itertools.batched (3.12) / pairwise (3.10), functools.cache, copy.deepcopy; more-itertools / toolz.")
det("utilities.js-helpers", "utilities", "js",
    r"\b(function\s+|const\s+|let\s+)(debounce|throttle|deepClone|cloneDeep|deepMerge|deepEqual|isEqual|groupBy|keyBy|chunk|uniq|uniqBy|flatten|range|sleep|delay|memoize|pick|omit|uuid|generateId|randomId|clamp|sortBy|partition|zip|isEmpty|capitalize|camelCase|snakeCase|kebabCase|once)\b\s*(=|\(|<)",
    "Generic helpers. structuredClone, Object.groupBy, crypto.randomUUID, Array.prototype.flat (builtin); es-toolkit / remeda.")
det("utilities.go-helpers", "utilities", "go",
    r"\bfunc\s+(Contains|Map|Filter|Reduce|Keys|Values|Uniq|Unique|Chunk|Min|Max|Ptr|ToPtr)\[",
    "Generic helpers. slices / maps (stdlib, Go 1.21+), samber/lo.")

# Cheap pre-check per detector: it runs only on files whose lowercased text contains one of these.
PRE = {
    "dates.recurrence-defs": ("recur", "occurrence", "repeat", "next_run", "nextrun", "schedule", "rrule"),
    "dates.business-days": ("holiday", "business", "working", "workday"),
    "dates.cron": ("cron",),
    "data.aggregation-defs": ("group", "aggregat", "pivot", "percentile", "median", "average", "rolling", "histogram", "std", "variance", "weighted", "sum", "count"),
    "storage.ttl": ("ttl", "expir", "max_age", "maxage"),
    "storage.memo-defs": ("memo", "cached", "lru"),
    "storage.file-helpers": ("write", "dir", "walk", "tree", "chunk", "upload", "download"),
    "storage.object-storage": ("s3", "presign", "signedurl", "storage"),
    "database.sql-strings": ("select", "insert", "update", "delete"),
    "database.sql-strings-js": ("select", "insert", "update", "delete"),
    "database.sql-strings-go": ("select", "insert", "update", "delete"),
    "database.pagination": ("paginat", "offset"),
    "database.ddl-in-code": ("create table", "alter table"),
    "database.connection-helpers": ("conn", "db", "session", "transaction"),
    "queues.job-tables": ("status",),
    "queues.skip-locked": ("skip locked",),
    "queues.job-defs": ("queue", "worker", "process_", "retry", "reschedul", "dispatch", "scheduler"),
    "validation.validator-defs": ("valid",),
    "validation.regex-validators": ("re", "pattern"),
    "state.emitters": ("emit", "subscribe", "publish", "event", "listener", "observable", "signal"),
    "state.state-machines": ("transition", "state"),
    "parsing.manual-markup": ("<",),
    "parsing.parser-defs": ("pars", "lex", "token", "grammar"),
    "parsing.transform-defs": ("transform", "map", "convert", "normali"),
    "auth.password-hashing": ("password", "passwd", "pwd", "salt"),
    "auth.jwt-by-hand": ("jwt", "bearer", "id_token"),
    "auth.weak-randomness": ("random",),
    "auth.permission-checks": ("admin", "role", "permission", "owner", "can"),
    "auth.custom-auth-defs": ("token", "password", "authenticat", "oauth"),
    "auth.session-cookies": ("cookie",),
    "auth.hmac": ("hmac",),
    "networking.retry-loops": ("retr", "attempt", "tries"),
    "networking.backoff": ("attempt", "retr", "tries", "backoff"),
    "networking.rate-limits": ("limit", "throttl", "bucket", "breaker"),
    "networking.url-building": ("http", "?"),
    "documents.shell-converters": ("subprocess", "exec", "spawn", "os.system"),
    "documents.html-strings": ("<",),
    "documents.file-types": ("%pdf", "png", "mime", "guess_"),
    "documents.extension-checks": ("endswith",),
    "search.like-queries": ("like", "contains", "$regex"),
    "search.in-memory": ("lower",),
    "search.algorithms": ("levenshtein", "damerau", "jaro", "soundex", "metaphone", "gram", "bm25", "idf", "inverted", "cosine", "sequencematcher", "close_matches"),
    "search.engines": ("elastic", "opensearch", "meili", "typesense", "algolia", "solr", "whoosh", "tantivy", "lunr", "flexsearch", "minisearch", "fuse", "pgvector", "tsvector", "ts_rank", "tsquery", "fts5"),
    "testing.logger-defs": ("logg",),
    "testing.manual-timing": ("start",),
    "testing.correlation-ids": ("request_id", "requestid", "correlation", "trace_id", "traceid", "x-request-id"),
    "testing.error-reporting": ("traceback", "error", "exception", "alert"),
    "config.bool-parsing": ("true", "strtobool", "bool"),
    "config.loader-defs": ("config", "settings", "conf", "env"),
    "formatting.float-money": ("price", "amount", "total", "cost", "balance", "fee", "tax"),
    "formatting.currency-strings": ("$", "€", "£", "₪", "¥", ".2f"),
    "formatting.units": ("1024", "size", "bytes"),
    "formatting.plurals": ("plural", "'s'", "\"s\""),
    "formatting.case-and-slugs": ("slug", "camel", "snake", "kebab", "case", "accent"),
    "formatting.phone": ("phone",),
}
for _d in D:
    _d.setdefault("pre", PRE.get(_d["id"]))

# ---------------------------------------------------------------------------------------------
# Libraries that do the same job. Two from one group in one manifest is a strong lead.
# ---------------------------------------------------------------------------------------------
OVERLAPS = {
    "pypi": {
        "HTTP client": ["requests", "httpx", "aiohttp", "urllib3", "pycurl", "treq"],
        "Dates": ["arrow", "pendulum", "pytz", "dateparser", "delorean", "maya", "whenever"],
        "Validation": ["pydantic", "marshmallow", "cerberus", "jsonschema", "voluptuous", "msgspec", "schema", "schematics", "valideer"],
        "JSON": ["orjson", "ujson", "simplejson", "python-rapidjson", "msgspec"],
        "Retries": ["tenacity", "backoff", "retrying", "stamina", "retry", "retry2"],
        "Task queue / scheduler": ["celery", "rq", "dramatiq", "huey", "arq", "taskiq", "procrastinate", "apscheduler", "schedule"],
        "Logging": ["loguru", "structlog", "logbook"],
        "ORM": ["sqlalchemy", "peewee", "tortoise-orm", "pony", "databases", "records"],
        "Postgres driver": ["psycopg2", "psycopg2-binary", "psycopg", "asyncpg", "pg8000"],
        "Dataframes": ["pandas", "polars", "dask", "modin", "vaex"],
        "PDF": ["reportlab", "fpdf", "fpdf2", "weasyprint", "pdfkit", "xhtml2pdf", "pypdf", "pypdf2", "pdfplumber", "pdfminer-six", "pymupdf"],
        "Spreadsheets": ["openpyxl", "xlsxwriter", "xlrd", "xlwt", "pyexcel"],
        "Cache": ["cachetools", "diskcache", "dogpile-cache", "aiocache", "cachelib"],
        "Settings": ["pydantic-settings", "environs", "dynaconf", "python-decouple", "everett"],
        "CLI": ["click", "typer", "fire", "docopt", "cleo"],
        "HTTP mocking (tests)": ["responses", "respx", "requests-mock", "vcrpy", "httpretty", "pytest-httpx"],
        "Clock mocking (tests)": ["freezegun", "time-machine"],
        "Test data": ["factory-boy", "polyfactory", "mimesis", "model-bakery"],
    },
    "npm": {
        "HTTP client": ["axios", "node-fetch", "got", "ky", "superagent", "undici", "ofetch", "cross-fetch", "isomorphic-fetch", "request"],
        "Dates": ["moment", "moment-timezone", "dayjs", "date-fns", "luxon", "@js-joda/core", "spacetime"],
        "Validation": ["zod", "yup", "joi", "valibot", "ajv", "superstruct", "class-validator", "io-ts", "arktype", "@sinclair/typebox"],
        "Utility belt": ["lodash", "lodash-es", "underscore", "ramda", "es-toolkit", "remeda", "radash"],
        "Client state": ["redux", "@reduxjs/toolkit", "zustand", "jotai", "recoil", "mobx", "valtio", "nanostores"],
        "Server state": ["@tanstack/react-query", "swr", "@apollo/client", "urql", "react-query"],
        "Logging": ["winston", "pino", "bunyan", "loglevel", "consola", "signale"],
        "Test runner": ["jest", "vitest", "mocha", "jasmine", "ava"],
        "HTTP mocking (tests)": ["msw", "nock", "fetch-mock", "axios-mock-adapter", "jest-fetch-mock"],
        "Queues / schedulers": ["bull", "bullmq", "bee-queue", "agenda", "pg-boss", "graphile-worker", "node-cron", "cron", "node-schedule", "croner", "inngest", "@trigger.dev/sdk"],
        "ORM / DB access": ["prisma", "@prisma/client", "drizzle-orm", "typeorm", "sequelize", "kysely", "knex", "@mikro-orm/core", "mongoose", "objection"],
        "CSV": ["papaparse", "csv-parse", "fast-csv", "csv-parser", "d3-dsv"],
        "PDF": ["pdfkit", "pdf-lib", "jspdf", "pdfmake", "@react-pdf/renderer"],
        "IDs": ["uuid", "nanoid", "cuid", "@paralleldrive/cuid2", "ulid", "ulidx"],
        "Class names": ["clsx", "classnames"],
        "Env": ["dotenv", "envalid", "@t3-oss/env-core", "@t3-oss/env-nextjs", "env-var"],
        "CLI": ["commander", "yargs", "meow", "cac", "citty"],
        "Markdown": ["marked", "markdown-it", "remark", "showdown", "micromark"],
    },
    "go": {
        "Logging": ["github.com/sirupsen/logrus", "go.uber.org/zap", "github.com/rs/zerolog"],
        "Retries": ["github.com/cenkalti/backoff/v4", "github.com/avast/retry-go/v4", "github.com/hashicorp/go-retryablehttp"],
        "HTTP router": ["github.com/gin-gonic/gin", "github.com/labstack/echo/v4", "github.com/go-chi/chi/v5", "github.com/gorilla/mux", "github.com/gofiber/fiber/v2"],
        "SQL": ["gorm.io/gorm", "github.com/jmoiron/sqlx", "github.com/Masterminds/squirrel", "github.com/uptrace/bun", "entgo.io/ent"],
    },
}

# A dependency is declared, yet custom code near it does the same job: use what you already have.
BYPASSED = [
    ("pypi", ["tenacity", "backoff", "stamina", "retrying"], ["networking.retry-loops", "networking.backoff"], "retry library installed, retry loops still hand-written"),
    ("pypi", ["python-dateutil"], ["dates.recurrence-defs", "dates.calendar-math"], "python-dateutil installed (rrule, relativedelta), calendar logic still hand-written"),
    ("pypi", ["pandas", "polars", "duckdb"], ["data.aggregation-defs", "data.manual-groupby", "data.row-loops"], "dataframe library installed, aggregations still hand-written"),
    ("pypi", ["pydantic", "msgspec", "marshmallow", "attrs", "cattrs"], ["validation.isinstance-chains", "validation.key-checks", "validation.serialization"], "schema library installed, payloads still checked or serialised by hand"),
    ("pypi", ["cachetools", "diskcache", "aiocache"], ["storage.dict-cache", "storage.ttl"], "cache library installed, caches still hand-rolled"),
    ("pypi", ["structlog", "loguru"], ["testing.print-logging", "testing.logger-defs"], "logging library installed, print() or custom loggers still in use"),
    ("pypi", ["pydantic-settings", "environs", "dynaconf"], ["config.env-reads", "config.bool-parsing"], "settings library installed, environment still read ad hoc"),
    ("pypi", ["celery", "rq", "dramatiq", "arq", "taskiq", "huey", "procrastinate", "apscheduler"], ["queues.polling-loops", "queues.job-tables", "queues.in-process"], "task queue installed, background work still hand-rolled"),
    ("pypi", ["httpx", "requests"], ["networking.url-building"], "HTTP client installed, query strings still concatenated"),
    ("pypi", ["opentelemetry-api", "opentelemetry-sdk", "prometheus-client", "sentry-sdk"], ["testing.manual-timing", "testing.error-reporting", "testing.correlation-ids"], "observability SDK installed, timing or error reporting still by hand"),
    ("pypi", ["python-slugify", "inflect", "humanize", "babel", "phonenumbers"], ["formatting.case-and-slugs", "formatting.plurals", "formatting.units", "formatting.currency-strings", "formatting.phone"], "formatting library installed, formatting still by hand"),
    ("pypi", ["more-itertools", "toolz", "cytoolz", "funcy"], ["utilities.py-helpers"], "utility library installed, helpers still hand-written"),
    ("npm", ["p-retry", "async-retry", "axios-retry", "ky", "ofetch"], ["networking.retry-loops", "networking.backoff"], "retry-capable package installed, retry loops still hand-written"),
    ("npm", ["date-fns", "dayjs", "luxon", "moment", "@js-joda/core"], ["dates.calendar-math-js", "dates.timezones-js"], "date library installed, millisecond date math still by hand"),
    ("npm", ["rrule"], ["dates.recurrence-defs"], "rrule installed, recurrence still hand-written"),
    ("npm", ["lodash", "lodash-es", "es-toolkit", "remeda", "radash", "ramda"], ["utilities.js-helpers", "data.manual-groupby-js"], "utility library installed, helpers still hand-written"),
    ("npm", ["zod", "valibot", "yup", "joi", "ajv", "arktype"], ["validation.typeof-checks", "validation.serialization-js"], "schema library installed, payloads still checked by hand"),
    ("npm", ["@tanstack/react-query", "swr"], ["state.fetch-in-effect"], "server-state library installed, data still fetched in effects"),
    ("npm", ["zustand", "jotai", "@reduxjs/toolkit", "nanostores", "valtio"], ["state.stores", "state.emitters"], "state library installed, stores still hand-rolled"),
    ("npm", ["lru-cache", "quick-lru"], ["storage.map-cache", "storage.ttl"], "cache library installed, caches still hand-rolled"),
    ("npm", ["pino", "winston", "consola"], ["testing.console-logging", "testing.logger-defs"], "logger installed, console.* still in use"),
    ("npm", ["@t3-oss/env-core", "@t3-oss/env-nextjs", "envalid", "env-var"], ["config.env-reads"], "env library installed, process.env still read ad hoc"),
    ("npm", ["bullmq", "pg-boss", "graphile-worker", "inngest", "@trigger.dev/sdk"], ["queues.polling-loops-js", "queues.job-tables", "queues.in-process-js"], "job queue installed, background work still hand-rolled"),
    ("npm", ["papaparse", "csv-parse", "fast-csv"], ["parsing.manual-csv"], "CSV library installed, rows still split by hand"),
    ("npm", ["msw", "nock"], ["testing.http-mocks"], "HTTP mocking library installed, fetch still patched by hand"),
    ("go", ["github.com/cenkalti/backoff/v4", "github.com/avast/retry-go/v4", "github.com/hashicorp/go-retryablehttp"], ["networking.retry-loops", "networking.backoff"], "retry library installed, retry loops still hand-written"),
    ("go", ["github.com/samber/lo"], ["utilities.go-helpers"], "samber/lo installed, generic helpers still hand-written"),
]

# File-name tokens that say which domain a file implements.
NAME_HINTS = [
    ("dates", r"date|dates|datetime|time|times|tz|timezone|calendar|recur\w*|schedul\w*|holiday\w*|cron\w*|rrule"),
    ("data", r"calc\w*|stats?|statistics|aggregat\w*|analytics|pivot|math|compute\w*|metrics?_?calc"),
    ("storage", r"cache\w*|storage|persist\w*|blob|s3|uploads?|files?|fs"),
    ("database", r"db|dao|repo|repository|repositories|query|queries|sql|orm|migrat\w*|crud"),
    ("queues", r"queues?|workers?|jobs?|tasks?|consumer\w*|producer\w*|dispatch\w*|background"),
    ("validation", r"valid\w*|schemas?|serial\w*|marshal\w*|dto|dtos"),
    ("state", r"state|store|stores|reducers?|context|machine|fsm"),
    ("parsing", r"pars\w*|lexer|tokeni[sz]\w*|transform\w*|convert\w*|mappers?|extract\w*|normali[sz]\w*"),
    ("auth", r"auth\w*|jwt|tokens?|sessions?|permissions?|rbac|acl|passwords?|crypto|oauth|login|security"),
    ("networking", r"client|clients|http|retry|retries|webhooks?|rate_?limit\w*|throttl\w*|fetcher|integrations?"),
    ("documents", r"pdf|excel|xlsx|csv|docx?|images?|thumbnails?|templates?|reports?|exports?"),
    ("search", r"search\w*|indexer|indexing|fuzzy|matcher|matching|ranking"),
    ("testing", r"log|logs|logger|logging|tracing|tracer|telemetry|monitor\w*|sentry|observab\w*|instrument\w*"),
    ("config", r"config\w*|settings|env|environment|cli|args"),
    ("formatting", r"format\w*|money|currency|prices?|units?|slug\w*|i18n|locale|humani[sz]\w*|strings?|text"),
    ("utilities", r"utils?|utilities|helpers?|common|misc|tools|shared"),
]
NAME_HINT_RE = [(d, re.compile(r"^(" + p + r")$")) for d, p in NAME_HINTS]


# ---------------------------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------------------------
def rel(path):
    p = os.path.relpath(path)
    return p.replace(os.sep, "/")


def walk(paths):
    for root in paths:
        if os.path.isfile(root):
            yield rel(root)
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDE_DIRS and not d.startswith("."))
            for f in sorted(filenames):
                yield rel(os.path.join(dirpath, f))


def lang_of(path):
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return LANG_BY_EXT.get(ext)


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return None
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    if b"\0" in raw[:4096]:
        return None
    return raw.decode("utf-8", errors="replace")


def code_lines(text):
    return sum(1 for line in text.splitlines() if line.strip())


def name_tokens(path):
    base = path.rsplit("/", 1)[-1]
    base = base.rsplit(".", 1)[0] if "." in base else base
    base = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", base)
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+", base) if t]


# ---------------------------------------------------------------------------------------------
# Manifests
# ---------------------------------------------------------------------------------------------
MANIFEST_NAMES = {"package.json", "pyproject.toml", "Pipfile", "go.mod", "Cargo.toml", "Gemfile", "composer.json", "setup.cfg"}
REQ_RE = re.compile(r"(^|/)requirements[^/]*\.(txt|in)$")


def norm_py(name):
    return re.sub(r"[-_.]+", "-", name).lower().strip()


def req_name(spec):
    spec = spec.strip()
    if not spec or spec.startswith(("#", "-", "git+", "http:", "https:", "file:", ".")):
        return None
    m = re.match(r"([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    return norm_py(m.group(1)) if m else None


def load_toml(text):
    try:
        import tomllib  # Python 3.11+
        return tomllib.loads(text)
    except Exception:
        return None


def parse_manifest(path):
    """Return (ecosystem, set(names), runtime) for one manifest."""
    text = read_text(path) or ""
    base = path.rsplit("/", 1)[-1]
    names, runtime = set(), None
    if base == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return "npm", names, None
        for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
            names.update((data.get(key) or {}).keys())
        runtime = ((data.get("engines") or {}).get("node"))
        return "npm", names, ("node " + runtime) if runtime else None
    if base == "pyproject.toml":
        data = load_toml(text)
        if data is not None:
            proj = data.get("project") or {}
            specs = list(proj.get("dependencies") or [])
            for group in (proj.get("optional-dependencies") or {}).values():
                specs += group
            for group in (data.get("dependency-groups") or {}).values():
                specs += [s for s in group if isinstance(s, str)]
            tool = data.get("tool") or {}
            specs += list((tool.get("uv") or {}).get("dev-dependencies") or [])
            poetry = tool.get("poetry") or {}
            names.update(norm_py(k) for k in (poetry.get("dependencies") or {}) if k.lower() != "python")
            names.update(norm_py(k) for k in (poetry.get("dev-dependencies") or {}))
            for group in (poetry.get("group") or {}).values():
                names.update(norm_py(k) for k in (group.get("dependencies") or {}))
            names.update(filter(None, (req_name(s) for s in specs)))
            runtime = proj.get("requires-python") or (poetry.get("dependencies") or {}).get("python")
        else:  # crude fallback for Python < 3.11
            for block in re.findall(r"(?ms)^\s*(?:dependencies|dev-dependencies|[\w-]+)\s*=\s*\[(.*?)\]", text):
                names.update(filter(None, (req_name(s) for s in re.findall(r"['\"]([^'\"]+)['\"]", block))))
            m = re.search(r"requires-python\s*=\s*['\"]([^'\"]+)", text)
            runtime = m.group(1) if m else None
        return "pypi", names, ("python " + str(runtime)) if runtime else None
    if base == "Pipfile":
        data = load_toml(text) or {}
        for key in ("packages", "dev-packages"):
            names.update(norm_py(k) for k in (data.get(key) or {}))
        return "pypi", names, None
    if base == "setup.cfg":
        m = re.search(r"(?ms)^install_requires\s*=\s*(.*?)(^\S|\Z)", text)
        if m:
            names.update(filter(None, (req_name(s) for s in m.group(1).splitlines())))
        return "pypi", names, None
    if REQ_RE.search(path):
        names.update(filter(None, (req_name(line) for line in text.splitlines())))
        return "pypi", names, None
    if base == "go.mod":
        for m in re.finditer(r"(?m)^\s*(?:require\s+)?([\w.\-]+\.[\w]+/[\w./\-]+)\s+v[\w.\-+]+([^\n]*)", text):
            if "// indirect" not in m.group(2):
                names.add(m.group(1))
        m = re.search(r"(?m)^go\s+([\d.]+)", text)
        return "go", names, ("go " + m.group(1)) if m else None
    if base == "Cargo.toml":
        data = load_toml(text) or {}
        for key in ("dependencies", "dev-dependencies", "build-dependencies"):
            names.update((data.get(key) or {}).keys())
        return "cargo", names, None
    if base == "Gemfile":
        names.update(re.findall(r"(?m)^\s*gem\s+['\"]([\w\-]+)['\"]", text))
        return "rubygems", names, None
    if base == "composer.json":
        try:
            data = json.loads(text)
        except ValueError:
            return "composer", names, None
        for key in ("require", "require-dev"):
            names.update(k for k in (data.get(key) or {}) if "/" in k)
        return "composer", names, None
    return None, names, None


def ancestor_manifests(paths):
    """Manifests in the directories above each scope path, up to the repo root (the cwd).
    A scope like services/api still sees the dependencies its parent directories declare."""
    root = os.path.abspath(".")
    found = []
    for p in paths:
        d = os.path.abspath(p)
        if not os.path.isdir(d):
            d = os.path.dirname(d)
        while d != root and d.startswith(root + os.sep):
            d = os.path.dirname(d)
            try:
                names = sorted(os.listdir(d))
            except OSError:
                continue
            for n in names:
                path = rel(os.path.join(d, n))
                if os.path.isfile(path) and is_manifest(path) and path not in found:
                    found.append(path)
    return found


def is_manifest(path):
    base = path.rsplit("/", 1)[-1]
    return base in MANIFEST_NAMES or bool(REQ_RE.search(path))


# ---------------------------------------------------------------------------------------------
# Scan
# ---------------------------------------------------------------------------------------------
def scope_flags(pattern):
    """Python 3.11+ rejects a global (?i) after the start. Patterns here write case-insensitive
    top-level alternatives as `|(?i)...`; turn each into a scoped (?i:...) group."""
    parts = pattern.split("|(?i)")
    out = []
    for i, part in enumerate(parts):
        ci = i > 0 or part.startswith("(?i)")
        if i == 0 and ci:
            part = part[4:]
        out.append(("(?i:%s)" if ci else "(?:%s)") % part)
    return "|".join(out)


def compile_detectors(domains):
    out = []
    for d in D:
        if domains and d["domain"] not in domains:
            continue
        try:
            rx = re.compile(scope_flags(d["pattern"]), re.MULTILINE)
            also = re.compile(scope_flags(d["also"]), re.MULTILINE) if d.get("also") else None
            skip = re.compile(scope_flags(d["skip"])) if d.get("skip") else None
        except re.error as exc:
            sys.exit("bad pattern in %s: %s" % (d["id"], exc))
        langs = None if d["langs"] == "*" else set(d["langs"].split(","))
        out.append(dict(d, rx=rx, also_rx=also, skip_rx=skip, lang_set=langs))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", default=["."], help="scope paths (default: the whole repo)")
    ap.add_argument("--domains", help="comma-separated domain keys: " + ",".join(k for k, _ in DOMAINS))
    ap.add_argument("--top", type=int, default=12, help="files listed per detector (default 12)")
    ap.add_argument("--examples", type=int, default=3, help="example lines per detector (default 3)")
    ap.add_argument("--json", metavar="FILE", help="also write the full result as JSON")
    args = ap.parse_args()

    domains = None
    if args.domains:
        domains = {s.strip() for s in args.domains.split(",") if s.strip()}
        unknown = domains - set(DOMAIN_LABEL)
        if unknown:
            sys.exit("unknown domain(s): %s. Known: %s" % (", ".join(sorted(unknown)), ", ".join(DOMAIN_LABEL)))
    for p in args.paths:
        if not os.path.exists(p):
            sys.exit("no such path: " + p)

    detectors = compile_detectors(domains)
    lang_files = defaultdict(int)
    lang_lines = defaultdict(int)
    manifests = []
    results = {d["id"]: {} for d in detectors}  # id -> {path: [(line, text), ...]}
    name_hits = defaultdict(list)  # domain -> [(lines, path)]
    files_scanned = 0
    seen_manifests = set()

    for path in ancestor_manifests(args.paths) + list(walk(args.paths)):
        if is_manifest(path):
            if path in seen_manifests:
                continue
            seen_manifests.add(path)
            eco, names, runtime = parse_manifest(path)
            if eco:
                manifests.append(dict(path=path, ecosystem=eco, deps=sorted(names), runtime=runtime))
            continue
        lang = lang_of(path)
        if not lang or GENERATED_RE.search(path):
            continue
        text = read_text(path)
        if text is None:
            continue
        files_scanned += 1
        is_test = bool(TEST_RE.search(path))
        if MIGRATION_RE.search(path):
            continue
        nlines = code_lines(text)
        lang_files[lang] += 1
        lang_lines[lang] += nlines
        if not is_test:
            named = None
            for tok in name_tokens(path):
                for dom, rx in NAME_HINT_RE:
                    if rx.match(tok):
                        named = dom
                        break
                if named:
                    break
            if named and (not domains or named in domains):
                name_hits[named].append((nlines, path))
        newlines = None
        lower = text.lower()
        for d in detectors:
            if d["lang_set"] is not None and lang not in d["lang_set"]:
                continue
            if bool(d.get("tests")) != is_test:
                continue
            if d["skip_rx"] is not None and d["skip_rx"].search(path):
                continue
            if d.get("pre") and not any(w in lower for w in d["pre"]):
                continue
            ms = list(d["rx"].finditer(text))
            if len(ms) < d.get("min", 1):
                continue
            if d["also_rx"] is not None and not d["also_rx"].search(text):
                continue
            if newlines is None:
                newlines = [i for i, ch in enumerate(text) if ch == "\n"]
                lines = text.split("\n")
            hits = []
            for m in ms:
                ln = bisect.bisect_left(newlines, m.start()) + 1
                hits.append((ln, lines[ln - 1].strip()[:160]))
            results[d["id"]][path] = hits

    # --- dependency analysis ---
    def nearest_manifests(path, eco):
        """Manifests of one ecosystem whose directory contains path."""
        out = []
        for m in manifests:
            if m["ecosystem"] != eco:
                continue
            mdir = m["path"].rsplit("/", 1)[0] if "/" in m["path"] else ""
            if not mdir or path.startswith(mdir + "/"):
                out.append(m)
        return out

    overlaps = []
    for m in manifests:
        deps = {norm_py(x) if m["ecosystem"] == "pypi" else x for x in m["deps"]}
        for job, group in OVERLAPS.get(m["ecosystem"], {}).items():
            have = [g for g in group if g in deps]
            if len(have) > 1:
                overlaps.append(dict(manifest=m["path"], job=job, packages=have))

    eco_of_lang = {"py": "pypi", "js": "npm", "go": "go"}
    bypassed = []
    for eco, pkgs, det_ids, msg in BYPASSED:
        for det_id in det_ids:
            for path, hits in results.get(det_id, {}).items():
                lang = lang_of(path)
                if eco_of_lang.get(lang) != eco:
                    continue
                for m in nearest_manifests(path, eco):
                    deps = {norm_py(x) if eco == "pypi" else x for x in m["deps"]}
                    have = [p for p in pkgs if p in deps]
                    if have:
                        bypassed.append(dict(packages=have, manifest=m["path"], detector=det_id, path=path,
                                             line=hits[0][0], hits=len(hits), note=msg))
                        break

    # --- output ---
    out = sys.stdout
    scope = " ".join(args.paths)
    print("package-opportunities scan  |  scope: %s  |  files scanned: %d" % (scope, files_scanned), file=out)
    print("Every line below is a LEAD. Read the code before it becomes a finding.", file=out)

    print("\n== 1. Stack ==", file=out)
    for lang, n in sorted(lang_files.items(), key=lambda kv: -kv[1]):
        print("  %-6s %6d files  %8d non-blank lines" % (lang, n, lang_lines[lang]), file=out)
    runtimes = sorted({m["runtime"] for m in manifests if m["runtime"]})
    for f in (".python-version", ".nvmrc", ".node-version", ".tool-versions", "runtime.txt"):
        if os.path.isfile(f):
            first = ((read_text(f) or "").strip().splitlines() or [""])[0]
            runtimes.append("%s: %s" % (f, first))
    print("  runtimes: " + ("; ".join(map(str, runtimes)) if runtimes else "(none declared)"), file=out)
    print("  manifests: %d" % len(manifests), file=out)
    for m in manifests[:40]:
        print("    %-9s %4d deps  %s" % (m["ecosystem"], len(m["deps"]), m["path"]), file=out)
    if len(manifests) > 40:
        print("    ... %d more" % (len(manifests) - 40), file=out)

    print("\n== 2. Dependencies ==", file=out)
    counts = defaultdict(int)
    for m in manifests:
        for dep in m["deps"]:
            counts[(m["ecosystem"], norm_py(dep) if m["ecosystem"] == "pypi" else dep)] += 1
    if counts:
        print("  most-declared (ecosystem, package, manifests):", file=out)
        for (eco, dep), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:30]:
            print("    %-9s %-40s %d" % (eco, dep, n), file=out)
    print("\n  -- overlapping libraries (two packages for one job in one manifest) --", file=out)
    if overlaps:
        for o in overlaps:
            print("    %-24s %s  ->  %s" % (o["job"], ", ".join(o["packages"]), o["manifest"]), file=out)
    else:
        print("    (none)", file=out)
    print("\n  -- installed but bypassed (dependency declared, custom code beside it does its job) --", file=out)
    if bypassed:
        seen = set()
        for b in bypassed:
            key = (b["detector"], b["path"])
            if key in seen:
                continue
            seen.add(key)
            print("    %s:%d  [%s, %d hits]  %s (%s)" % (b["path"], b["line"], b["detector"], b["hits"], b["note"], ", ".join(b["packages"])), file=out)
    else:
        print("    (none)", file=out)

    print("\n== 3. Custom code by name (files whose names say what they implement; biggest first) ==", file=out)
    for dom, label in DOMAINS:
        if domains and dom not in domains:
            continue
        files = sorted(name_hits.get(dom, []), reverse=True)
        if not files:
            continue
        total = sum(n for n, _ in files)
        print("  %s  (%d files, %d lines)" % (label, len(files), total), file=out)
        for n, p in files[: min(args.top, 8)]:
            print("    %6d  %s" % (n, p), file=out)

    print("\n== 4. Domain detectors ==", file=out)
    summary = []
    for dom, label in DOMAINS:
        if domains and dom not in domains:
            continue
        dets = [d for d in detectors if d["domain"] == dom]
        dom_files, dom_hits, lines_out = set(), 0, []
        for d in dets:
            res = results[d["id"]]
            if not res:
                continue
            nhits = sum(len(h) for h in res.values())
            dom_hits += nhits
            dom_files.update(res)
            lines_out.append("  -- %s  (%d hits in %d files)" % (d["id"], nhits, len(res)))
            lines_out.append("     %s" % d["hint"])
            ranked = sorted(res.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            for path, hits in ranked[: args.top]:
                lines_out.append("     %4d  %s:%d" % (len(hits), path, hits[0][0]))
            if len(ranked) > args.top:
                lines_out.append("           ... %d more files" % (len(ranked) - args.top))
            shown = 0
            for path, hits in ranked:
                for ln, txt in hits[:1]:
                    lines_out.append("       e.g. %s:%d: %s" % (path, ln, txt))
                    shown += 1
                if shown >= args.examples:
                    break
        print("\n# %s [%s]" % (label, dom), file=out)
        if lines_out:
            print("\n".join(lines_out), file=out)
        else:
            print("  (no leads)", file=out)
        summary.append((dom, label, len(dom_files), dom_hits, len(name_hits.get(dom, []))))

    print("\n== 5. Domain summary (map the domains with the most leads first) ==", file=out)
    print("  %-46s %6s %6s %6s" % ("domain", "files", "hits", "named"), file=out)
    for dom, label, nfiles, nhits, named in sorted(summary, key=lambda s: (-s[2], -s[3])):
        print("  %-46s %6d %6d %6d" % (label + " [" + dom + "]", nfiles, nhits, named), file=out)
    print("\nNext: read the code behind each lead, then map every domain (opportunity, covered, keep custom, not present).", file=out)

    if args.json:
        data = dict(
            scope=args.paths, files_scanned=files_scanned,
            languages={k: dict(files=lang_files[k], lines=lang_lines[k]) for k in lang_files},
            manifests=manifests, overlaps=overlaps, bypassed=bypassed,
            named={dom: [dict(path=p, lines=n) for n, p in sorted(v, reverse=True)] for dom, v in name_hits.items()},
            detectors=[dict(id=d["id"], domain=d["domain"], hint=d["hint"],
                            files=[dict(path=p, hits=[dict(line=ln, text=t) for ln, t in h]) for p, h in sorted(results[d["id"]].items())])
                       for d in detectors if results[d["id"]]],
        )
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
        print("JSON written to " + args.json, file=out)


if __name__ == "__main__":
    main()
