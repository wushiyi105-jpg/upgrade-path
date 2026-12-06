# Upgrade Path

A dependency and API migration desk: turn version changes into risk decisions, a six-phase task board, migration commands, and reviewable verification records.

Version `0.3.0` is a runnable product slice, **not a formal commercial acceptance**.

## What it does

- Persists projects, dependencies, plans, tasks, capability runs, pending sends, and settings in SQLite
- Scores risk from major jumps, breaking flags, dependency count, and verification state
- Generates six phases per dependency: freeze, compatibility, migrate, verify, rollout, rollback
- Parses pasted PASS/FAIL output and updates verification tasks
- Optional BYOK: AES-GCM encrypted key at rest, send preview plus explicit confirmation, timeout, daily budget, and local fallback
- Exports project, latest plan, and capability runs as JSON without the API key

## Pages

- `/` project desk
- `/projects/new` new upgrade
- `/projects/<id>` project workbench and send confirmation
- `/settings` local/BYOK configuration and connection check
- `/help` usage and limits

## Capabilities

All four capabilities run locally by default: judge, explain, generate, and tool observation. In BYOK mode, a user-supplied OpenAI-compatible endpoint is called only after reviewing and confirming the exact send scope. The preview is bound to endpoint, model, key fingerprint, timeout, and output ceiling. A pending send can be cancelled; an in-flight upstream request cannot be force-stopped. Failures can fall back to the local deterministic path.

## Run

```bash
python -m pip install -e .
python -m app.cli demo
python -m app.cli serve --port 8080
```

CI runs domain, storage, HTTP-flow, and synthetic-model endpoint tests on Python 3.10 and 3.12. No real key or real provider is used.

Author: Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
