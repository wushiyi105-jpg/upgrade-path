# Upgrade Path

A dependency and API migration desk: turn version changes into risk decisions, a six-phase task board, migration commands, and reviewable verification records.

Version `0.4.0` is a runnable product slice, **not a formal commercial acceptance**.

## What it does

- Persists projects, dependencies, plans, tasks, capability runs, pending sends, and settings in SQLite
- Scores risk from major jumps, breaking flags, dependency count, and verification state
- Generates six phases per dependency: freeze, compatibility, migrate, verify, rollout, rollback
- Parses pasted PASS/FAIL output through a read-only tool registry and records the observation trace
- Optional BYOK: AES-GCM encrypted key at rest, full untruncated preview with a content digest, settings-generation binding, timeout, daily budget, and local fallback
- Writes a result and its terminal state in one transaction; a late result cannot overwrite failed/expired/completed work
- Exports project, latest plan, and capability runs as JSON without the API key

## Pages

- `/` project desk
- `/projects/new` new upgrade
- `/projects/<id>` project workbench and send confirmation
- `/settings` local/BYOK configuration and connection check
- `/help` usage and limits

## Capabilities

All four capabilities run locally by default: judge, explain, generate, and tool observation. In BYOK mode, a user-supplied OpenAI-compatible endpoint is called only after reviewing and confirming the exact send scope. The preview is complete and untruncated and is bound to a project snapshot, plan version, content digest, endpoint, model, key fingerprint, settings generation, timeout, and output ceiling. Tool observation may use at most three steps, but **each step is previewed and confirmed separately**; the first step sends the exact saved messages, and a later step is sent only after its actual tool observation has been shown and confirmed. A pending send can be cancelled; an in-flight upstream request cannot be force-stopped. Failures can fall back to the local deterministic path.

The runtime is split into `app/ports` protocols and `app/adapters` implementations. Alembic migrations live in `migrations/`; a pre-Alembic 0.3.2 database is stamped at the baseline and upgraded with its project, plan, and run data preserved.

## Run

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

CI runs domain, storage, HTTP-flow, stepwise-confirmation, full-preview, late-completion, read-only-tool, and synthetic-model endpoint tests on Python 3.10 and 3.12, plus Alembic legacy migration, a wheel install job, and Chromium UI evidence. No real key or real provider is used.

Author: Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
