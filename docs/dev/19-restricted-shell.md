# Restricted Shell

## What this is

A real `ssh` connection, from the customer's own terminal, into a genuine
interactive bash shell — not a browser text box, not an allow-listed
single-command runner. `ssh env-<environment-id>@<gateway-host> -p
<gateway-port>` gets you a full session: `cd`, pipes, environment
variables, multi-command scripts, all of it. The restriction isn't "which
commands you can type" — it's what the account you land in is allowed to
do at all: a non-root user with no `sudo` binary anywhere on the box, no
capabilities, no network, and a hard memory/process ceiling.

This replaced an earlier design (`environment.shell_command` /
`_SHELL_ALLOWLIST`, a single first-word-matched command runner over HTTP)
that existed only because local dev had no real per-tenant container to
exec into yet — wiring real exec behind that endpoint at the time would
have run arbitrary commands with the Django/Celery process's own
privileges, on the actual host. That gap is closed for real now, described
below, not routed around.

## Architecture

```
customer's terminal
   │  ssh env-<id>@gateway -p 2222
   ▼
environments/sshd.py  (asyncssh-based gateway, run via `manage.py runsshd`)
   │  1. validate_public_key: look up the offered key's fingerprint in
   │     accounts.SSHPublicKey → resolves to a platform user
   │  2. re-run the *same* role check the rest of the app uses
   │     (environments.views._can_shell / _can_operate) against the
   │     environment named in the SSH username
   │  3. on success: deployment_engine.adapter.get_engine().shell_target(environment)
   ▼
a real, isolated container for this one environment
   │  docker exec -it -u app <container> bash -l
   │  (a real pty, piped bidirectionally to the SSH channel)
   ▼
customer's shell session — uid 10001, no sudo binary, no network,
--cap-drop=ALL, memory/pids-limited
```

Every session's start/end is written to the audit trail
(`environment.shell_session`, with the acting user, timestamps, and
duration) via the same `audit.models.record()` helper every other
state-changing action in this codebase uses — nothing shell-specific about
how it's logged.

## SSH keys

`accounts.SSHPublicKey` is account-level, the same model GitHub/GitLab use:
a user registers one or more public keys under Settings
(`/api/auth/ssh-keys/`), each stored with a real SHA256 fingerprint
computed the same way `ssh-keygen -lf` computes it (hash of the decoded
key blob, not the ASCII "type base64" line — those are different digests,
confirmed against real `ssh-keygen` output while building this). The
gateway's `validate_public_key` looks up that fingerprint; no match, no
auth attempt proceeds — nothing about *which* environment was being
targeted is revealed to an unauthenticated or unrecognized key.

## Role enforcement

The SSH username is `env-<environment UUID>`. On the offered key matching
a registered user, the gateway resolves that `Environment` and calls
`environments.views._can_shell` (an alias of `_can_operate`) — the exact
same function `EnvironmentShellConnectView` (the HTTP endpoint the
dashboard's Shell tab calls to render the connect command) and every other
role-gated environment action already use. One rule, checked in one place,
reused everywhere:

- Owner/Admin: shell into any environment in the project.
- Developer: staging/development only, never production.
- Tester: no shell access at all, on any environment.

A denied key/environment combination fails at SSH auth (`Permission
denied (publickey)`), before any container is touched.

## Container isolation

`deployment_engine/adapter.py`'s `DeploymentEngine` Protocol has
`shell_target(environment) -> ShellTarget` (container ref + the non-root
user to exec as) and `teardown_shell_target(environment)`.

`FakeEngine` (local dev) implements this for real against the local Docker
daemon:

- The restricted `app` user (uid 10001, `/bin/bash`, no password) is baked
  into a small custom image (`runcify-shell-sandbox:latest`, built once
  from `debian:stable-slim` + `useradd` at build time) rather than created
  at container start. This matters: creating the user *at container start*
  under `--cap-drop=ALL` fails outright (`useradd: failure while writing
  changes to /etc/shadow`) because modifying `/etc/shadow` needs
  capabilities like `CAP_CHOWN`/`CAP_DAC_OVERRIDE` that a fully
  capability-dropped root doesn't have, even though it's still uid 0.
  Reproduced directly against a `--cap-drop=ALL` container while building
  this, before switching to baking the user in at image-build time (a
  normal, non-restricted `docker build`, so it never needs any capability
  at runtime).
- The per-environment container itself (`runcify-shell-<environment.id>`,
  one per environment, created lazily on first connection and reused
  after) runs with `--network=none`, `--cap-drop=ALL`,
  `--security-opt=no-new-privileges`, `--memory=128m`, `--pids-limit=64`,
  no host mounts, no Docker socket. `sudo` is never installed in the image
  at all — `sudo anything` fails with "command not found," not a
  permission error someone might try to work around.
- Building the image via docker-py's `images.build()` hits a real
  environment quirk worth knowing about: the SDK unconditionally calls the
  configured Docker credential store (`get_all_credentials()`) to build
  registry auth headers on *every* build/push call, regardless of whether
  the build needs one. A broken/absent `docker-credential-desktop` helper
  (present on this dev machine) makes every SDK build call fail outright.
  The `docker` CLI doesn't hit that path for a same-machine build with no
  registry push, so `_ensure_sandbox_image` shells out to `docker build`
  directly instead of using the SDK for that one call — `containers.run()`
  via the SDK is unaffected and used normally.

`CoolifyEngine.shell_target()` is a documented `NotImplementedError` for
now: a real deploy execs into the environment's own already-running app
container (not a second sandbox container — there's no reason to
duplicate it), as whatever non-root user that image's Dockerfile already
runs as. Wiring that up is part of `docs/install/04-deployment-engine-
setup.md`, same as every other Coolify-backed method in that adapter.

## What's still a known limitation

- Terminal resize after the session starts isn't propagated to the pty —
  initial size is set correctly from the client's `pty-req`, but an SSH
  client resizing its window mid-session won't currently reach the
  container. Not a security gap, just a rough edge for long full-screen
  sessions (`vim`, `htop`).
- The gateway binds `127.0.0.1` only by default (`SSH_GATEWAY_HOST`) —
  putting it behind a real public bastion host/DNS name is a production
  deployment concern, not something this doc's local-dev scope covers.
