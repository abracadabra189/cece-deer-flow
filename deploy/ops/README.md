# Operations console (`deploy/ops/`)

A standalone, read-only web page for looking at users, their runs and their
conversations. It is deliberately separate from the application:

- it does **not** run inside the Gateway, import `deerflow`/`app`, or share a
  connection pool with the agent runtime;
- it only issues `SELECT` statements; the database role is read-only and
  `default_transaction_read_only` is on;
- it uses its own compose file, so starting or stopping it never touches the
  Gateway, frontend, Postgres or Redis;
- it has one operator account (`OPS_USERNAME`) with a PBKDF2 password hash and a
  signed session cookie, because a LAN bind without a login exposes every
  conversation on the database.

It answers: *who used the system, what did they ask, what did the assistant
answer, how many tokens did it cost, and which runs failed.*

## What it reads

| Table | Used for |
| --- | --- |
| `users` | owner email, role, disabled flag |
| `threads_meta` | conversation title and owner |
| `runs` | status, model, tokens, timing, `first_human_message`, `last_ai_message`, error |
| `run_events` | full message timeline for one conversation (only when you open it) |
| MySQL `st_mgr_user` (optional) | `name`, `company`, `code` / `account` / `mobile`, matched against the PG email prefix |

## User mapping (optional)

Set the `OPS_MYSQL_*` variables and the console shows the MySQL `name` instead
of the raw email. The match is:

```
LOWER(st_mgr_user.code) == LOWER(prefix of users.email before "@")
```

Only emails on `OPS_MAP_EMAIL_DOMAIN` (default `users.deerflow.internal`) are
eligible. The prefix is matched against `code` first, then `account`, then the
digits of `mobile`, because an internal account may log in with any of them:

- `sh02311@users.deerflow.internal` → `code = SH02311` → shows `张三`
- `18939869352@users.deerflow.internal` → `mobile = 18939869352` → shows the
  name of that row

The email stays visible underneath the name. Personal accounts (`@qq.com`,
`@163.com`, ...) are never mapped and keep their email, even if their prefix
happens to look like a code or mobile. If MySQL is unconfigured or unreachable,
every user falls back to email and the page still works; the mapping is cached
for `OPS_CODE_CACHE_SECONDS` (default 300).

The same row's `company` drives the run-list company filter and the scope
switcher.

The MySQL account should be read-only. Only `SELECT` on `a_sh_mgr.st_mgr_user`
is issued; table and column names come from validated identifiers, never from
request input.

The run list touches `run_events` only for the optional tool summary. The
conversation page reads at most 1,000 message rows for one thread; the run
detail page reads one run's events through `(thread_id, run_id)`.

## Setup

1. Create the read-only role. Run [`sql/readonly_role.sql`](sql/readonly_role.sql)
   as a superuser, after changing the database name, password and schema.
   The CECE deployments use `postgres_schema: deerflow`, so the tables are
   `deerflow.runs`, `deerflow.users`, etc., not `public.*`.

   ```bash
   psql "postgresql://cece:<superuser-password>@172.25.18.172:15432/<database>"
   # inside psql: SELECT current_database(); SHOW search_path;
   ```

2. Create the environment file:

   ```bash
   cd deploy/ops
   cp .env.example .env
   # edit OPS_DATABASE_URL, OPS_DB_SCHEMA and DEER_FLOW_NETWORK
   ```

   Use the dedicated `ops_readonly` password, never the superuser password.
   Find the network name with `docker network ls | grep cece`.

   - **Same Docker host (recommended):** join the application network and
     address Postgres by container name:
     `postgresql+asyncpg://ops_readonly:<pw>@cece-harness-dev172-postgres:5432/deerflow`
     with `DEER_FLOW_NETWORK=cece-harness-dev172-net`.
   - **Outside the Docker network:** use the published port
     (`172.25.18.172:15432`) and make sure the firewall only allows your host.

3. Build and start:

   ```bash
   docker compose -f docker-compose.ops.yaml up -d --build
   ```

   The published address is `${OPS_BIND_HOST:-127.0.0.1}:${OPS_PORT:-17179}`.
   Keep `OPS_BIND_HOST=127.0.0.1` and use a tunnel, or set a LAN IP and restrict
   the firewall.

4. Open it:

   ```bash
   # loopback bind:
   ssh -L 17179:127.0.0.1:17179 <user>@<host>
   # then: http://127.0.0.1:17179

   # LAN bind (OPS_BIND_HOST=192.168.x.y):
   # http://192.168.x.y:17179
   ```

   `GET /healthz` returns `ok` when the database is reachable and never requires
   a session. The login page asks for `OPS_USERNAME` and the password whose hash
   is in `OPS_PASSWORD_HASH`.

## Login

One account, no user table. The password is stored as
`pbkdf2_sha256$<iterations>$<salt>$<digest>` and the session is an HMAC-signed,
`HttpOnly`, `SameSite=Lax` cookie (`OPS_SESSION_HOURS`, default 12). After five
failed attempts in five minutes the client IP is blocked for five minutes.

Generate the two secrets once:

```bash
cd deploy/ops
python -c "import auth; print(auth.hash_password('your-password'))"
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put the first line in `OPS_PASSWORD_HASH` (single-quoted, because it contains
`$`) and the second in `OPS_SESSION_SECRET`. Changing `OPS_SESSION_SECRET`
invalidates every session. There is no password-reset flow: replace the hash and
recreate the container. Set `OPS_COOKIE_SECURE=1` only when traffic reaches the
console over HTTPS.

Limits: the cookie is the only credential, there is no per-user audit and no
CSRF token (the login form is the only state-changing endpoint). Anyone who can
read `.env` can read every conversation the console shows.

## Deploy on the server

Run the console on the same Docker host as the application so it can reach
Postgres by container name and does not depend on a laptop.

1. Copy this directory to the server:

   ```bash
   scp -r deploy/ops root@<server>:/opt/cece-ops
   ```

2. Create `.env` on the server and use the application container names:

   ```dotenv
   OPS_DATABASE_URL=postgresql+asyncpg://ops_readonly:<password>@cece-harness-test224-postgres:5432/cece
   OPS_DB_SCHEMA=deerflow
   OPS_MYSQL_HOST=192.168.202.147
   OPS_MYSQL_PORT=3306
   OPS_MYSQL_USER=a_sh_hydc_read
   OPS_MYSQL_PASSWORD="..."
   OPS_MYSQL_DB=a_sh_mgr
   OPS_MYSQL_TABLE=st_mgr_user
   OPS_MYSQL_CODE_COLUMN=code
   OPS_MYSQL_MOBILE_COLUMN=mobile
   OPS_MYSQL_NAME_COLUMN=name
   OPS_MYSQL_COMPANY_COLUMN=company
   OPS_MYSQL_ACCOUNT_COLUMN=account
   OPS_MAP_EMAIL_DOMAIN=users.deerflow.internal
   OPS_BIND_HOST=127.0.0.1
   OPS_PORT=17179
   OPS_ENV=test224
   OPS_ORG_COMPANY=武汉市经济和信息化局
   OPS_ORG_LABEL=武汉经信局
   OPS_USERNAME=roottt
   OPS_PASSWORD_HASH='pbkdf2_sha256$...'
   OPS_SESSION_SECRET=<random-32-bytes>
   SKILLS_HOST_DIR=/opt/cece-harness-test224/skills
   DEER_FLOW_NETWORK=cece-harness-test224-net
   ```

   `dev172` uses `cece-harness-dev172-postgres` and
   `cece-harness-dev172-net`. The `ops_readonly` role must already exist on the
   target database; otherwise run [`sql/readonly_role.sql`](sql/readonly_role.sql).

3. Deploy and check:

   ```bash
   cd /opt/cece-ops
   bash deploy-server.sh
   ```

4. Access:

   - `OPS_BIND_HOST=127.0.0.1`: `ssh -L 17179:127.0.0.1:17179 root@<server>`,
     then open `http://127.0.0.1:17179`.
   - `OPS_BIND_HOST=<server-lan-ip>`: open `http://<server-lan-ip>:17179`, log
     in, and restrict the firewall to trusted sources.

## Cost estimate

DeepSeek-V4.1-Flash prices are CNY per million tokens, evaluated in
`OPS_TZ` (default Asia/Shanghai):

| Window | Input | Output | Cache-hit input |
| --- | ---: | ---: | ---: |
| DeepSeek idle 22:00–08:00 | 1 | 4 | 0.02 |
| DeepSeek peak 08:00–22:00 | 2 | 8 | 0.04 |
| Qwen3.8-Flash (flat) | 0.8 | 2.7 | 0.1 |

Qwen3.8-Flash also has a 5-minute explicit cache-creation rate of 1.25 per
million tokens. It is applied when a usage bucket carries
`cache_creation_tokens`; stored run usage currently records only
`cache_read_tokens`, so existing runs price cache creation at zero.

- The run's **start time** decides the window; a run crossing the boundary is
  not split.
- `cache_read_tokens` is part of `input_tokens`; that share is priced at the
  cache rate, not the full input rate.
- A run with an unpriced model (for example `qwen4-max`) shows `≥` because
  the total is a lower bound. Hover the value, or open the run, for the
  breakdown and the unpriced model names.
- Rules live in [`pricing.py`](pricing.py); add another model prefix there.
- Cost appears in the run list, run detail, the home dashboard, the abnormal page
  and the usage page.

## Pages

- `/` — the home page defaults to seven days. It shows distinct active users,
  runs, failures and timeouts, estimated cost, and up to five recent failures.
  The 224 deployment uses `OPS_ENV=test224`.
- `/runs` — recent runs (default 7 days), with user/status/origin/company/keyword
  filters, tool summary, error type, duration, token split and trace. Name,
  company and email share a column to leave more space for the question.
- `/users` — every user, ranked by runs in the window, with tokens and failures.
- `/abnormal` — merged diagnosis page: `view=failures` has failure rate, error
  types, daily failures and recent failures; `view=performance` has the largest
  runs by tokens, duration and model calls, successful-run duration charts,
  and stale runs. `/errors` and
  `/outliers` redirect here.
- `/skills` — skills actually loaded per run (`skill_usages`), plus explicit
  `@` references and middleware activations; `/skills/{name}` shows one skill.
- `/usage` — daily tokens by model family with an estimated cost line, and
  uncached input, cached input and output with a cache-hit rate line. Days
  without input have no hit rate. Tables rank models and users by tokens
  and show daily totals.
- A scope switcher in the nav (`全部用户` / company label) applies every page;
  `/org` redirects to `/?org=1`.
- `/runs/{run_id}` — one run's error, token split, loaded skills and event
  timeline.
- `/threads/{thread_id}` — the message timeline: user input, assistant answers,
  and collapsed tool results.

On the home page, use the date buttons for 7, 14, or 30 days, or open
**更多筛选** for a user, source or custom period. The other five pages offer
1, 7 and 30 days or a custom period. **重置筛选** restores the page defaults
and keeps the organization and the selected diagnosis tab.

The home page combines daily run outcomes and distinct users on a shared date
axis. Select a day in the chart or the daily table to open its run records
within the current rolling window and organization, user and source filters.
The consumption chart stacks daily Token usage by model family and overlays
estimated model cost by run start date. A run can contribute to several model
families through its per-model usage records. Unattributed usage has its own
segment. An open point indicates a partial cost and a gap indicates a day
with unpriced usage and no priced amount. Days without activity show zero.
The first and last calendar days can be partial. `/trends` redirects to `/`.

## Monitoring scope

The six pages share one scope switcher in the nav: `全部用户` (default) and the
company label. Choosing the company appends `org=1` to the current URL, and every
page, filter and drill-down keeps it, so all dimensions are computed with
`user_id = ANY(<company members>)`:

| Setting | Meaning |
| --- | --- |
| `OPS_ORG_COMPANY` | `st_mgr_user.company` value, default `武汉市经济和信息化局` |
| `OPS_ORG_LABEL` | switcher and banner label, default `武汉经信局` |
| `/org` | shortcut that redirects to `/?org=1` |

Membership is matched like the rest of the console: only
`@users.deerflow.internal` accounts participate, and the email prefix must equal
`code`, `account` or the digits of `mobile` in `st_mgr_user`. Company rows
without a matching PG account are not shown; the banner reports the matched
count and the MySQL total, so an empty scope is explicit rather than a silent
empty table.

The scope reuses the standard queries, including the optional user filter in the
skill queries, so its cost is the same as the corresponding global page and it is
cached for 60 seconds. It is read-only and adds no write path.

## Skill display names

The `/skills` page shows the `display_name` from each `SKILL.md` frontmatter and
keeps the raw name underneath. The skills tree is mounted read-only at
`/skills`:

- from `deploy/ops`, `../../skills` is the repository copy (the default);
- on the server set `SKILLS_HOST_DIR` to the deployment's skills directory,
  for example `/opt/cece-harness-test224/skills`;
- when the tree is absent or a skill has no matching file, the raw name is
  shown instead.

Activation labels are translated:

| Raw value | Label | Meaning |
| --- | --- | --- |
| `automatic` | 自动 | The model found and loaded the skill itself |
| `slash` | 手动 | The user selected it explicitly with `/skill` or `@skill` |

`用户指定（@）` counts explicit `skill_references` in user messages;
`激活记录` counts middleware activation events; `技能发现（describe）` is only
catalog discovery, not usage.

## Usability notes

- Day presets (`今天 / 7天 / 30天`) and `重置` keep the other filters.
- The run list has a multi-select company filter (`st_mgr_user.company`). The
  dropdown renders the top 15 companies by member count; typing searches the
  whole catalog through `GET /api/companies` (50 results per query) and keeps
  selected companies pinned. It intersects with the name and scope filters;
  picking a company whose accounts have never logged in shows an explicit empty
  state.
- The model filter was removed; the model column and the home dashboard model
  table remain.
- Tool details are hidden by default; `工具 加载` or `?details=1` fetches them.
- The run list is paginated (`OPS_PAGE_LIMIT`, default 200 per page); every
  filter and the scope survive paging. Conversation pages show 100 messages per
  page.
- `失败 / 中断` matches `error`, `timeout` and `interrupted`; the individual
  statuses remain available.
- The nav shows `OPS_ENV` (for example `test224`) and a refresh button. The
  footer shows the render time and the cost legend (`≥` means an unpriced model
  is present).
- Run/trace is placed before the wide tool/model columns; the run detail page
  has the full timeline and the per-run cost breakdown.
- Users show relative last-active time; the failure count links to the filtered
  run list.
- The layout includes a skip link, `aria-current` on the active tab, visible
  focus rings and a `<main>` landmark.

Skill counts use three different signals and should not be mixed:

| Signal | Source | Meaning |
| --- | --- | --- |
| Loaded | `llm.ai.response` → `additional_kwargs.skill_usages` | The skill content was actually read in that run |
| Explicit reference | `llm.human.input` → `additional_kwargs.skill_references` | The user selected the skill with `@` |
| Activation | `middleware:skill_activation` | The middleware activated a skill |
| Discovery | `llm.tool.result` containing `describe_skill` | The model only looked up the catalog; not usage |

Loaded counts deduplicate repeated reads inside one run and exclude subagent
loads.

## Impact on production

Measured on the 224 database (2026-11-26; 260 runs, ~9,000 events):

| Query | Server time | Plan |
| --- | ---: | --- |
| Run list (200 rows) | 2.5 ms | sequential scan of `runs` + sort |
| Error types | 5.7 ms | scan of `run_events`, 37 matches |
| Thread page (1,000 messages) | 0.6 ms | bitmap index on `(thread_id, category, seq)` |
| Outliers / trends | 0.3–0.5 ms | `runs` only |
| Tool aggregate | ~725 ms | on by default; scans `run_events` and parses JSON. Use `details=0` to hide |
| Skill aggregate | ~497 ms | scans `run_events` for `skill_usages`; cached 60 s |
| Per-user tool events | ~223 ms | `user_id` index + JSON parse |

| Concern | Measure |
| --- | --- |
| Query load | Only when a page is opened; tool/skill aggregates are cached 60 s and can be hidden |
| Slow queries | `statement_timeout=5s` on the connection |
| Writes | Impossible: read-only role + `default_transaction_read_only` |
| Locks | Plain `SELECT`; no `FOR UPDATE`, no advisory locks, no blocking of event writes |
| Connections | One idle session; 27 of 100 `max_connections` in use |
| Process isolation | Separate container, `mem_limit: 512m`, `cpus: 1`, `read_only` rootfs |
| Blast radius | `docker compose -f docker-compose.ops.yaml down` ends it completely |

Two honest caveats:

- `runs` has no index on `created_at`, so the list query is a sequential scan.
  It is milliseconds at 226 rows but grows with the table. If it becomes slow,
  add an index during a quiet window (this is a production schema change):
  `CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_runs_created_at ON deerflow.runs (created_at DESC);`
- The tool aggregate runs by default (about 0.4–0.8 s of database time). Use the
  "隐藏" link or `?details=0` to skip it. If it becomes slow as the event table
  grows, index `(run_id, event_type)` or keep it hidden by default.

If the keyword search becomes slow on a large `runs` table, add a
trigram index during a quiet window:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_runs_first_human_trgm
  ON runs USING gin (first_human_message gin_trgm_ops);
```

## Notes and limits

- **Login is a single shared account.** It keeps casual visitors out of a LAN
  bind; it is not an audit trail. Rotate `OPS_PASSWORD_HASH` and
  `OPS_SESSION_SECRET` when someone leaves, and keep `.env` readable only by
  the operator (`chmod 600`).
- **Data is live**, not a snapshot: it reads the application database directly.
  A read replica is unnecessary at this query volume; add one only if the page
  becomes multi-user or starts running heavy aggregations.
- **Tool output is truncated** to 4,000 characters per message in the page.
- The page is Chinese-only and uses the server timezone from `OPS_TZ`.
- If the deployment sets `database.postgres_schema`, set `OPS_DB_SCHEMA` to the
  same value so the role's `search_path` matches.
- The event-table aggregates are the only queries that grow with history. They
  have a 5 s statement timeout, a 60 s cache and a time window; if they become
  slow, hide the tool column or add the indexes listed above.

## Tests

The tests do not need a database:

```bash
cd backend
uv run --no-sync python -m pytest ../deploy/ops/tests -q
```
