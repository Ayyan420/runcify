# First Deployment Smoke Test

This is your end-to-end proof that everything from `install/01` through
`install/07` actually works together — the same milestone named in
`docs/README.md`: signup → GitHub → deploy → prod/staging → push → logs →
domain → backup/restore.

The deploy engine itself is tested on every push (`deployment_engine/test_docker_live.py`). What this page checks is *your* install: DNS,
certificates, GitHub App, e-mail and payments. Go through it before inviting any real customer.

## 1. Create a test account

- Go to `https://runcify.yourdomain.com`, sign up with a real email you
  control, verify it.
- Confirm a Workspace was created (check Django Admin at `/admin/`).

## 2. Connect GitHub

- Click "Deploy a project" → connect GitHub → install the App on a test
  repo (use a small real Odoo addons repo, or a minimal Node "hello world").
- Confirm `GitHubInstallation` row exists, `repo_full_name` matches.

## 3. Deploy the Node test app

- Choose stack: Node.js. Choose the smallest Plan.
- Start the trial (no card needed; its length is set in Platform configuration).
- Confirm: `Project`, `Subscription(status=trialing)`, two `Environment`
  rows (production, staging) all created.
- Watch the deployment progress in the UI — confirm live logs stream.
- Once deployed, visit `<project>-production.apps.yourdomain.com` — confirm
  it loads with a valid SSL cert (padlock, no warnings).

## 4. Push a change

- Push a small commit to the tracked branch.
- Confirm the webhook fires, a new `Deployment` row appears with
  `status=queued` → `building` → `succeeded`, and the live site updates.
- Push a second commit *immediately after* the first, before it finishes —
  confirm the second deploy queues instead of running concurrently (the
  lock rule from `dev/05-deployment-engine-adapter.md`).

## 5. Deploy the Odoo test app (separate project)

- Repeat steps 2-3 with an Odoo addons repo instead.
- Confirm the pinned Odoo version boots, the custom addon installs, and the
  site is reachable.
- Push a change to an addon, confirm the deploy sequence in
  `dev/06-odoo-pipeline.md` runs (maintenance mode briefly visible, then
  the update completes).

## 6. Backup and restore

- Trigger a manual backup (`POST /environments/{id}/backups/`) on the Odoo
  production environment.
- Confirm a `BackupRecord` appears and the file actually landed in your S3
  backup storage.
- Restore it into a new throwaway environment, confirm it boots with the
  data intact. Tear the throwaway environment down.

## 7. Trial expiry (accelerated test)

- In Django Admin (staff-only), manually set one test project's
  `trial_ends_at` to a few minutes in the future.
- Confirm the nightly job (trigger it manually via `manage.py` for the
  test, don't wait for the real schedule) transitions it to `expired`,
  stops routing, and — after the grace window — tears down its resources.
- Confirm the GitHub repo itself was untouched throughout.

## 8. Isolation check

- Create a second test account, a second project.
- Confirm account #1 cannot see account #2's projects, logs, or backups
  through the API (try the actual endpoints with account #1's token
  against account #2's resource IDs — expect 403/404, not data).

## If all of this passes

You've validated the Phase 0/MVP milestone end to end. Update this file
with the actual date you completed it and any deviations from what's
documented here — that becomes the first entry in your own operational
history, and the next real gap you'll hit is customer-visible features
(team roles, custom domains, live shell) that are deliberately out of this
doc set's scope, per `docs/README.md`.
