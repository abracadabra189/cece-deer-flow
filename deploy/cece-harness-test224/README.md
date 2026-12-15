# CECE Harness test224 deployment baseline

This directory holds the committed, secret-free configuration baseline for the `test224` environment.

Before deployment, copy the two templates to the deployment root using the runtime names below. Do not commit those runtime files or `.env`.

```bash
cp deploy/cece-harness-test224/config.example.yaml config.yaml
cp deploy/cece-harness-test224/extensions_config.example.json extensions_config.json
```

Populate `.env` with the values referenced by the templates, including `DASHSCOPE_API_KEY`, `DATABASE_URL`, and `HYDC_API_KEY`. `HYDC_API_KEY` is injected into sandbox containers only for the CECE HYDC Data Skill; do not put it in a prompt, a command-line argument, or a tracked file. The CECE MCP authorization variables remain documented in the extensions template but are not needed while those MCP servers are disabled.

Two session variables belong in `.env` as well:

- `AUTH_JWT_SECRET` pins the session/ticket signing key. Without it the Gateway generates `{DEER_FLOW_HOME}/.jwt_secret` and warns at startup, so losing or moving that home volume logs **every** user out at once. Set it explicitly, and use a **different value per environment** — one shared key would let a token minted by one environment pass signature checks in another.
- `DEER_FLOW_AUTH_ALLOW_INSECURE_PERSISTENT_COOKIE=1` makes the session cookie persistent over plain HTTP. Without it, a browser that reaches this deployment by IP or hostname over HTTP receives a session-scoped cookie and is signed out the moment the browser closes (mobile browsers evict it even sooner). The alternative is terminating HTTPS in front of nginx, which is the better long-term answer.

The Compose file passes both through `environment:` so this stack uses its own values even though the repository-root `.env` is also loaded as an `env_file`.

After changing `.env`, recreate the Gateway so its container receives the new environment. Use the isolated test224 Compose file at `docker/docker-compose.cece-harness-test224.yaml`; do not use the test224 Compose file.

```bash
docker compose --env-file .env -p cece-harness-test224 \
  -f docker/docker-compose.cece-harness-test224.yaml \
  -f docker/docker-compose.dood.yaml \
  up -d --no-deps --force-recreate gateway
```

## CeCe MCP endpoints

Use the [CeCe tool catalog](../../docs/guide/cece-mcp-tools.md) for the current service contracts. The existing Gateway aliases `pevc`, `park`, and `research` resolve to the upstream `finance`, `entity`, and `knowledge` routes. Keeping the aliases preserves tool names used by the Skills. The entity service uses port 18909 from outside its upstream container.

## Weekly financing collection

Deploy the Gateway image built from the same revision as the public skill. Keep the operator mounts for `/app/skills` (read-only) and `/app/backend/.deer-flow` (persistent). Apply the `weekly` server entry to the **active** extensions configuration, and the `mcp_tasks` and weekly skill policy entries to the **active** Gateway configuration. Restart the Gateway workers together after applying the task binding. The task runtime uses the existing PostgreSQL database. Keep the stdio server's cwd unset so Gateway pins each submit, status and cancellation to the correct thread.

The server reads upstream service URLs from `WEEKLY_MCP_CONFIG`. The deployment-private `WEEKLY_TASK_ROOT` holds restartable collection state and must be outside sandbox mounts. Each completed job publishes its materials under the submitting thread's workspace. This integration supports the unauthenticated internal CeCe HTTP endpoints configured in this deployment. Other environments use their own deployment paths and upstream URLs.

Validate through the running Gateway with a new chat explicitly selecting the weekly skill. Check that the first run submits `weekly_submit_collection` once, receives a task ID, and ends. Check the task via the thread's MCP task view. A completion notification starts the editorial run and leads to a presented HTML file. Count tokens across both runs. The Agent event log should contain zero individual `enterprise_`, `pevc_`, `park_` and `entity_resolve_` calls. With the weekly server unavailable, a fresh selected-skill request should end with an unavailable-service message and zero fallback queries. Run failure-injection checks in an isolated test Gateway.

## External-only sign-in (`auth.local`)

This baseline closes both local-auth gates, so the external user system is the only way in:

| Setting | Value | Effect |
|---|---|---|
| `auth.local.allow_registration` | `false` | `POST /api/v1/auth/register` → `403 registration_disabled` |
| `auth.local.password_login_enabled` | `false` | `POST /api/v1/auth/login/local` → `403 password_login_disabled`, ahead of the login throttle and of any credential check; `/setup-status` reports it and the login page replaces the password form with a notice |

Both live in `config.yaml` and are hot-reloadable, and neither revokes an already-issued session cookie — flipping them on a running deployment does not log anybody out. `/initialize` stays open, so a fresh install can still create its first admin.

Because there is no self-service way back in, two invariants must hold:

- `auth.external_user.admin_phones` is the **only** admin path once password login is closed, so keep at least one account in it (this baseline lists the two operator numbers). Role is decided when an account is *provisioned*, so add the entry before that account's first provision — an existing `user` row is not upgraded by a later call.
- Any 401 lands the browser on `/login`, which now offers no way in. The integrating system must own re-entry: generate `login_url` at click time (tickets live 120s) and open it as a top-level navigation, never inside an iframe, where `SameSite=Lax` cookies are not sent.

The rest of the session-durability checklist — cookie persistence over HTTP, the JWT secret, ticket TTL, `session_expiry_minutes`, account disable, `reset_admin.py` — is in `docs/EXTERNAL_USER_INTEGRATION.md` §3.6.

## Automatic skill synthesis (`auto_skill`)

The template enables post-run skill synthesis. After a completed run that made at least one successful tool call, the Gateway distils the run's data-fetch path (tools, arguments), reasoning logic, and answer format into a reusable `SKILL.md`. It is a pure side effect: extraction is in-memory, synthesis and writes happen on a background thread after a debounce window, and any failure is logged and dropped without touching the delivered answer.

Generated skills are published globally so every user sees the same version. Paths below use the host-side `DEER_FLOW_HOME` from `.env`; inside the Gateway container the same tree is `/app/backend/.deer-flow`:

- Current skill: `{DEER_FLOW_HOME}/integrations/skills/auto-skill/{name}/SKILL.md`
- Backups: `{DEER_FLOW_HOME}/auto-skill-backup/{name}/v{n}/SKILL.md`

`{name}` is stable (`{name_prefix}-{scenario-slug}`); updates replace the published body and move the previous version into the backup library instead of creating a new visible skill. The synthesizer model decides `create` / `update` / `no_change` per run, so repeated questions converge on one skill. Published bodies pass four gates: skill-name validation, frontmatter parsing, deterministic `SkillScan`, and optional LLM moderation (`skill_evolution.moderation_model_name`); with `skill_evolution.security_fail_closed: true`, an unavailable moderation model rejects the write rather than letting it through.

Two further quality gates apply before anything is written:

- **An `update` is verified, not trusted.** It must name at least one substantive reason (`new_tool`, `new_flow`, `answer_format`, `new_dimension`, `correction`, `fallback`), and `new_tool` is dropped unless the platform's own tool diff finds a tool the skill's text does not mention. A run that only differs in subject, values or wording (`examples_only` / `data_values` / `wording`) degrades to `no_change`, so a solved scenario is not rewritten on every run.
- **Generated bodies stay abstract.** Concrete entities (company/person/product/place names, codes, dates, amounts) may appear only in the `## 示例` section; `scenario`, `description` and the method sections describe a class of questions. A leak gets one repair attempt and is then redacted to `【实体】`. This keeps one skill usable for the next company in the same scenario.

Learned skills are also matched first: the system prompt lists them ahead of every other skill and instructs the agent to check them, then decide whether another skill is still needed. In this baseline `skills.deferred_discovery: true` renders that priority block *with descriptions*, which is what makes Chinese requests match an English slug.

`skill_evolution.enabled` must stay `false` here: it gates the agent-facing skill write tool, not auto-skill. Auto-skill borrows only the moderation settings.

`auto_skill` is hot-reloadable: toggling `enabled` applies on the next run, without a Gateway restart. The configured `model_name` must exist in `models[]`.

### Interaction with `skills.deferred_discovery`

This baseline sets `skills.deferred_discovery: true`, so the system prompt contains only a compact `<skill_index>` (skill names) and the agent fetches descriptions on demand. Auto-generated names are English slugs (for example `auto-enterprise-shareholder-structure`), which match Chinese questions weakly at the name-only level. If generated skills are not being picked up for Chinese queries, set `skills.deferred_discovery: false` to inject full descriptions (including Chinese trigger words) into the prompt. Both settings are hot-reloadable.

### Verification and rollback

1. Ask a question that requires the HYDC skill and completes normally.
2. Wait at least `debounce_seconds`, then check the Gateway log: `docker logs cece-harness-test224-gateway 2>&1 | grep "auto-skill"` (or the deployment's equivalent log source). Successful publications log `auto-skill published <name> v<n>`; a run that added nothing logs `auto-skill no_change ...`; a claimed update that failed verification logs `auto-skill update downgraded to no_change for <name>: ...`; a forced abstraction fix logs `auto-skill <name> redacted concrete entities from ...`.
3. Confirm the skill appears in `GET /api/skills` under the `integrations` category and in the filesystem path above.

To roll back, set `auto_skill.enabled: false` (effective next run) and delete `{DEER_FLOW_HOME}/integrations/skills/auto-skill` plus `{DEER_FLOW_HOME}/auto-skill-backup`. Individual scenarios can be restored from `auto-skill-backup/{name}/v{n}/`.

## Recursion limit

The template sets `recursion_limit: 1000` (equal to the default `max_recursion_limit`). The middleware chain consumes several LangGraph super-steps per logical turn, and HYDC research often needs `help` plus several `query` calls; the previous default could exhaust the step budget before a final answer was produced, and a truncated run has no learnable answer for auto-skill. Cost remains bounded by `token_budget.max_tokens`.
