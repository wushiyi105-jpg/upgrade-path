# Upgrade Path

A dependency and API migration desk: turn version changes into risk decisions, a six-phase task board, migration commands, and reviewable verification records.

Version `0.4.3` is a runnable product slice, **not a formal commercial acceptance**. Core capabilities require a configured OpenAI-compatible model; when nothing is configured the UI shows "model task unavailable (waiting for configuration)" instead of substituting rule output.

## What it does

- Persists projects, dependencies, plans, tasks, capability runs, pending sends, and settings in SQLite
- Scores risk from major jumps, breaking flags, dependency count, and verification state
- Generates six phases per dependency: freeze, compatibility, migrate, verify, rollout, rollback
- Sends pasted PASS/FAIL output through a read-only tool registry; the model chooses the next tool from real observations
- Core judge/explain/generate/observe runs go through BYOK: AES-GCM encrypted key at rest, full untruncated preview with a content digest, settings-generation binding, timeout, and daily budget
- Writes a result and its terminal state in one transaction; a late result cannot overwrite failed/expired/completed work
- Exports project, latest plan, and capability runs as JSON without the API key

## Pages

- `/` project desk
- `/projects/new` new upgrade
- `/projects/<id>` project workbench and send confirmation
- `/settings` BYOK configuration, model readiness, and connection check
- `/help` usage and limits

## Capabilities

Judge, explain, generate, and tool observation are model-driven by default. A user-supplied OpenAI-compatible endpoint is called only after reviewing and confirming the exact send scope. The preview is complete and untruncated and is bound to a project snapshot, plan version, content digest, endpoint, model, key fingerprint, settings generation, timeout, and output ceiling. Tool observation may use at most three steps, but **each step is previewed and confirmed separately**; the first step sends the exact saved messages, and a later step is sent only after its actual tool observation has been shown and confirmed. A pending send can be cancelled; an in-flight upstream request cannot be force-stopped. On failure, a clearly labelled local draft (`local-draft`, not a model result) can be kept for manual reference without updating the plan, or the user can re-run the model after fixing configuration.

The runtime is split into `app/ports` protocols and `app/adapters` implementations. Alembic migrations live in `migrations/`. Pre-Alembic 0.3.1 and 0.3.2 databases are classified by table/column signature, then upgraded in order through `0001_initial` → `0002_stepwise_pending` → `0003_remote_attempts` → `0004_preview_trust`; 0.3.1 receives its missing plan-version and pending-snapshot columns, while old 0.3.2/early-0.4.0 pending or running rows without a trusted project snapshot, send digest, or per-step authorization are retained but marked expired and must be previewed again. An unknown schema is rejected without writing a version table.

The daily budget is an append-only `remote_attempts` ledger keyed to the actual UTC attempt time. The attempt row is inserted in the same transaction that authorizes the request, so pending, cancelled, failed, and expired sends still count. Multi-step previews therefore cannot hide an already-issued request, and legacy `remote_calls` values are backfilled conservatively.

## Run

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

CI runs domain, storage, HTTP-flow, stepwise-confirmation, full-preview, late-completion, read-only-tool, and synthetic-model endpoint tests on Python 3.10 and 3.12, plus Alembic legacy migration, a wheel install job, and Chromium UI evidence. No real key or real provider is used.

Author: Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
