# Upgrade Path

A dependency and API migration desk: turn version changes into risk decisions, a six-phase task board, migration commands, and reviewable verification records.

Version `0.3.2` is a runnable product slice, **not a formal commercial acceptance**.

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

All four capabilities run locally by default: judge, explain, generate, and tool observation. In BYOK mode, a user-supplied OpenAI-compatible endpoint is called only after reviewing and confirming the exact send scope. The preview is complete and untruncated, and is bound to endpoint, model, key ciphertext fingerprint, settings generation, content digest, timeout, and output ceiling. A pending send can be cancelled; an in-flight upstream request cannot be force-stopped. Failures can fall back to the local deterministic path.

## Run

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

CI runs domain, storage, HTTP-flow, full-preview, late-completion, read-only-tool, and synthetic-model endpoint tests on Python 3.10 and 3.12, plus a wheel install job and Chromium UI evidence. No real key or real provider is used.

Author: Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
