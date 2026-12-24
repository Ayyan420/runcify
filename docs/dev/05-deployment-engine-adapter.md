# The deployment engine interface

All container work goes through one interface, `DeploymentEngine` in `backend/deployment_engine/adapter.py`. A view or a task never calls Docker itself. That keeps permissions and billing apart from containers, and lets the tests run without Docker.

| `DEPLOYMENT_ENGINE` | Class | Use |
|---|---|---|
| `docker` | `docker_engine.py` | Production. Docker on this machine or over SSH. See [Docker engine](21-docker-engine.md) |
| `fake` | `fake_engine.py` | Development and tests. Nothing really runs |
| `coolify` | `coolify_engine.py` | You already run Coolify and want deploys to go through it. Not everything below is available there |

`remote.py` is a thin layer for the web process: it passes the call to a worker and waits for the answer, so the web process needs no Docker access.

## What an engine does

Deploy and wait, stop, start without a build, delete, read status, logs and metrics, run a command, dump and restore data, neutralise a copy of production, and name the container for a terminal. The docstrings in `adapter.py` are the contract. The rules that matter most:

- **A failed deploy never replaces a running version.** The new container is started and checked first.
- `deploy()` may raise `DeploymentStillBuilding`. That is not a failure: the task asks again later and does not start a second build.
- `net_bytes()` returns `None` when it cannot tell, and then the environment is never put to sleep.

## What an engine does not do

Decide whether a deploy is allowed, take backups before a risky step, or know what a plan is. That is the work of `environments/tasks.py` and `environments/odoo_tasks.py`.

## One deploy at a time

`deployment_engine/locks.py` holds a lock per environment while a deploy runs. A push that arrives meanwhile waits; when several wait, all but the newest are cancelled. GitHub's delivery id is stored, so a message that arrives twice makes one deployment.

## Adding an engine

Write a class with the methods of the protocol, add it to `get_engine()`, and run `python manage.py engine_selftest` against it.
