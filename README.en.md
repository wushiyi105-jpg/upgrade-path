# Upgrade Path

A dependency and API migration desk: turn version changes into risk decisions, a six-phase task board, migration commands, and reviewable verification records.

Version `0.2.0` is a runnable product slice, **not a formal commercial acceptance**.

## What it does

- Persists projects, dependencies, plans, tasks, capability runs, and settings in SQLite
- Scores risk from major jumps, breaking flags, dependency count, and verification state
- Generates six phases per dependency: freeze, compatibility, migrate, verify, rollout, rollback
- Parses pasted PASS/FAIL output and updates verification tasks
- Exports project, latest plan, and capability runs as JSON

## Pages

- `/` project desk
- `/projects/new` new upgrade
- `/projects/<id>` project workbench
- `/settings` model and boundaries
- `/help` usage and limits

## Capabilities

All four capabilities are deterministic local simulations: judge, explain, generate, and tool observation. No external model or real key is used. Live-model BYOK, encryption, send confirmation, budgets, and cancellation are not implemented.

## Run

```bash
python -m pip install -e .
python -m app.cli demo
python -m app.cli serve --port 8080
```

## Test

```bash
python -m unittest discover -s tests -v
```

CI runs domain, storage, and HTTP-flow tests on Python 3.10 and 3.12.

Author: Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
