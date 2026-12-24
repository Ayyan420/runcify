# API reference

Every address the web app uses. The lists are written from the code (`python manage.py write_reference`), and a test fails when they are out of date.

- Base address: `https://console.example.com/api/`. Addresses end with a slash.
- Sign in with `POST /api/auth/login/`, then send `Authorization: Bearer <access token>`. The access token lasts 30 minutes, the refresh token 7 days (`POST /api/auth/refresh/`).
- You only see your own projects and the ones you are a member of. Something of another customer answers 404, not 403.
- Project lists, deployments, backups and similar lists come in pages of 20 with `next`, `previous` and `results`. Follow `next`.
- Errors are JSON in one of three forms: `{"error": {"code": "...", "message": "..."}}` for a rule of the platform, `{"field": ["..."]}` for a field, and `{"detail": "..."}` for sign-in and permission. The web app reads all three in `frontend/src/api`.
- Too many requests answer 429. The normal limits are 100 a minute without sign-in and 300 a minute with it. Sign-in codes, sign-up and similar are stricter (`DEFAULT_THROTTLE_RATES` in `backend/runcify/settings.py`).
- Webhooks are accepted only with a valid signature, and a message that arrives twice is applied once.
- The live terminal is a WebSocket (`/ws/term/`) opened with a one-time ticket from `/api/environments/{id}/shell/ticket/`. Live logs and build logs are ordinary requests the page repeats.

<!-- generated: python manage.py write_reference -->

## Sign-in and account

| Method | Address | What it does |
|---|---|---|
| POST | `/api/auth/signup/` | Create an account and its workspace, and send the confirmation e-mail |
| POST | `/api/auth/verify-email/resend/` | A new link for the signed-in person |
| POST | `/api/auth/verify-email/` | Confirm the address with the token from the e-mail |
| POST | `/api/auth/login/` | E-mail and password (and the two-factor code when it is on) for an access and a refresh token |
| POST | `/api/auth/forgot-password/` | E-mail a link to choose a new password |
| POST | `/api/auth/reset-password/` | Set a new password with the token from that e-mail |
| POST | `/api/auth/google/` | Sign in or sign up with a Google ID token |
| POST | `/api/auth/email-otp/request/` | E-mail a 6-digit sign-in code |
| POST | `/api/auth/email-otp/verify/` | Sign in with that code |
| POST | `/api/auth/impersonate/exchange/` | Second half of a staff member signing in as a customer: the one-time code for a limited token |
| POST | `/api/auth/refresh/` | A new access token for a refresh token |
| GET, PATCH | `/api/auth/me/` | The signed-in person: name, workspace and what they may do. PATCH changes the name |
| POST, DELETE | `/api/auth/me/avatar/` | POST a picture (multipart field `file`), DELETE to go back to the initials |
| GET | `/api/auth/github/url/` | Where to send the browser |
| POST | `/api/auth/github/` | Sign in or sign up with a GitHub code and state. Only a verified GitHub address counts |
| POST | `/api/auth/sso/2fa/` | Second step of Google/GitHub sign-in for accounts with 2FA |
| GET | `/api/auth/2fa/` | Is two-factor sign-in on, and how many recovery codes are left |
| POST | `/api/auth/2fa/setup/` | Starts enrolment; nothing is on until /confirm/ proves the app works |
| POST | `/api/auth/2fa/confirm/` | Turns 2FA on and returns the recovery codes, once |
| POST | `/api/auth/2fa/disable/` | Needs the password and a current code |
| POST | `/api/auth/change-password/` | Change the password. Ends the other sessions |
| GET, POST | `/api/auth/ssh-keys/` | Public keys for the SSH terminal |
| DELETE | `/api/auth/ssh-keys/{pk}/` | Remove a key |

## GitHub

| Method | Address | What it does |
|---|---|---|
| GET | `/api/github/install-url/` | Where to install the GitHub App |
| GET | `/api/github/installations/` | The installations GitHub confirmed for this person, newest first, so that a second project needs no new connection |
| GET | `/api/github/repos/` | The repositories of it that this person may open |
| GET | `/api/github/templates/` | Starter repositories per stack, for a new repository |
| GET | `/api/github/oauth-url/` | Where to sign in at GitHub. Carries a one-time state |
| POST | `/api/github/owners/` | Connects this person's GitHub: which installations they may use, and where a new repository can go |
| POST | `/api/github/create-repo/` | Create a repository from a starter in the person's account or organization |
| POST | `/api/github/detect-stack/` | Auto-detects stack and version (Odoo 17/18/19/20, Django, Node, FastAPI, Flask, Dockerfile) from repository name, branch, and repository structure |

## Public site and catalog

| Method | Address | What it does |
|---|---|---|
| GET | `/api/branding/` | Public. Name, logo, colours, texts and which sign-in buttons to show |
| GET | `/api/branding/stacks/` | Public stack catalog for the deploy form |
| GET | `/api/branding/databases/` | Public database catalog for the deploy form, controlled in Django Admin |
| POST | `/api/branding/contact/` | Public. The contact form of the website |

## Billing

| Method | Address | What it does |
|---|---|---|
| GET | `/api/billing/plans/` | Public. The plans, with `?stack=` for one stack |
| GET | `/api/billing/manual/methods/` | Empty when the operator has not set up bank transfer |
| GET, POST | `/api/billing/manual/payments/` | GET lists my payments; POST (multipart: method, months, reference, receipt) submits one for review |
| POST | `/api/billing/manual/payments/{payment_id}/cancel/` | Withdraw a transfer that staff have not looked at yet |
| GET | `/api/billing/manual/payments/{payment_id}/receipt/` | The owner of the payment, or staff |
| GET | `/api/billing/subscriptions/{subscription_id}/manual-quote/` | What a bank transfer for some months costs |
| GET, POST | `/api/billing/subscriptions/{subscription_id}/manual-payment/` | GET lists my payments; POST (multipart: method, months, reference, receipt) submits one for review |
| GET | `/api/billing/invoices/` | The customer's billing/payment history across every project in their workspace(s) |
| GET | `/api/billing/custom-invoices/` | Invoices staff wrote for the requester's workspace (only the workspace owner sees them) |
| POST | `/api/billing/custom-invoices/{invoice_id}/pay/` | The address of a page to pay it once by card |
| GET | `/api/billing/custom-invoices/{invoice_id}/pdf/` | The invoice as a PDF |
| GET | `/api/billing/custom-invoices/{invoice_id}/receipt/` | The receipt as a PDF, once it is paid |
| GET | `/api/billing/invoices/{invoice_id}/pdf/` | The invoice as a PDF |
| GET | `/api/billing/invoices/{invoice_id}/receipt/` | Paid invoices only |
| POST | `/api/billing/subscriptions/{subscription_id}/checkout/` | The address of a page to pay by card |
| PATCH | `/api/billing/subscriptions/{subscription_id}/change-plan/` | Move to another plan. Refused when the project uses more than that plan allows |
| PATCH | `/api/billing/subscriptions/{subscription_id}/add-ons/` | Extra memory, storage and staging on top of the plan |

## Regions

| Method | Address | What it does |
|---|---|---|
| GET | `/api/infrastructure/regions/` | The regions a project can be created in, with the free capacity |

## Projects and teams

| Method | Address | What it does |
|---|---|---|
| GET, POST | `/api/projects/` | Your projects. POST creates one: stack, version, database, repository, plan, period, region |
| GET | `/api/projects/role-matrix/` | What each role may do, for the Team tab |
| GET, POST | `/api/projects/roles/` | The named roles of the workspaces you own (and of the ones you belong to, to show names) |
| PATCH, DELETE | `/api/projects/roles/{role_id}/` | Change or remove a named role |
| GET | `/api/projects/enterprise-availability/` | Can the platform serve Odoo Enterprise, and may a customer bring their own repository |
| GET, DELETE | `/api/projects/{pk}/` | One project. DELETE needs the project name and the e-mailed code |
| POST | `/api/projects/{project_id}/delete-request/` | Emails a 10-minute code to the workspace owner |
| GET, PATCH | `/api/projects/{project_id}/enterprise/` | The Odoo Enterprise settings (the token is never returned) |
| GET, PATCH | `/api/projects/{project_id}/version/` | GET the versions this project's stack offers; PATCH {stack_version} to change it (applies at the next deploy) |
| GET, POST | `/api/projects/{project_id}/staging-prefix/` | GET the word and an example address; POST {prefix} to change it (owner or admin) |
| POST | `/api/projects/{project_id}/address/` | POST {environment_id, label} renames the platform-generated address (label.\<platform domain>) |
| GET | `/api/projects/{project_id}/github-status/` | GET how the GitHub connection is doing: installation, repository access now, and when GitHub last pushed us an event |
| GET | `/api/projects/{project_id}/features/` | What is switched on for this project, from its stack, plan and the asker's role |
| GET, POST | `/api/projects/{project_id}/revision/` | GET which exact image and commit run, and whether rebuilds are pinned |
| GET, POST | `/api/projects/{project_id}/region/` | Where the project runs, and the regions it could move to |
| GET | `/api/projects/{project_id}/branches/` | The branch names of the project's GitHub repository, to pick from |
| GET, POST, PATCH, DELETE | `/api/projects/{project_id}/webhooks/` | GET list, POST {kind, url, label}, PATCH/DELETE \<id>/: Slack, Discord or JSON addresses that also get this project's notifications |
| GET, POST, PATCH, DELETE | `/api/projects/{project_id}/webhooks/{webhook_id}/` | GET list, POST {kind, url, label}, PATCH/DELETE \<id>/: Slack, Discord or JSON addresses that also get this project's notifications |
| POST | `/api/projects/{project_id}/webhooks/{webhook_id}/test/` | Send a test message to it |
| GET, POST | `/api/projects/{project_id}/staging-access/` | Who may change staging and development environments |
| GET, POST, DELETE | `/api/projects/{project_id}/github-collaborators/` | The repository's own collaborators on GitHub: SEPARATE from the platform team |
| GET, POST, DELETE | `/api/projects/{project_id}/github-collaborators/{username}/` | The repository's own collaborators on GitHub: SEPARATE from the platform team |
| GET | `/api/projects/{project_id}/github-users/` | Find a GitHub user by name |
| POST | `/api/projects/{project_id}/leave/` | A team member removes themselves |
| GET, POST | `/api/projects/{project_id}/clone/` | A new project with the same repo, stack, database, runtime settings and plan, as a fresh project with its own trial |
| GET | `/api/projects/{project_id}/environments/` | Production, staging and development of a project |
| POST | `/api/projects/{project_id}/environments/development/` | Create a development environment for a branch. It starts empty |
| POST | `/api/projects/{project_id}/environments/staging/` | Add a staging environment with any name, beyond the plan's included count |
| GET | `/api/projects/{project_id}/members/` | The people of the project and their roles |
| PATCH, DELETE | `/api/projects/{project_id}/members/{member_id}/` | Remove a person from the team (and from the GitHub repository when they were added there) |
| GET, PATCH | `/api/projects/{project_id}/runtime-config/` | Install, build, start, migrate, worker and scheduler commands, port, health path, folders |
| GET, POST | `/api/projects/{project_id}/invitations/` | Open invitations. POST invites an address with a role |
| GET | `/api/projects/invitations/preview/` | GET ?token=...: what an invitation is for, so the page can say it before the person signs in |
| POST | `/api/projects/invitations/accept/` | Join a project with the token from the e-mail |

## Environments

| Method | Address | What it does |
|---|---|---|
| DELETE | `/api/environments/{environment_id}/` | Delete a staging or development environment. Production goes only with the project |
| GET | `/api/environments/{environment_id}/deployments/` | The deployments, newest first. `?status=` and `?q=` (commit, message, author) |
| POST | `/api/environments/{environment_id}/deployments/{deployment_id}/return/` | Put this earlier version live again |
| GET | `/api/environments/{environment_id}/commits/` | Commits of this environment's branch, newest first, to choose one to deploy |
| POST | `/api/environments/{environment_id}/outgoing-mail/` | POST {value: true\|false}: let this staging or development send real e-mail and run scheduled jobs |
| GET | `/api/environments/{environment_id}/uptime/` | Uptime checks and their percentage |
| GET, POST | `/api/environments/{environment_id}/alert-rules/` | Alert rules: a value, a limit and for how long |
| DELETE | `/api/environments/{environment_id}/alert-rules/{rule_id}/` | Remove an alert rule |
| GET | `/api/environments/{environment_id}/build-log/` | Lines of the current or latest deploy since `offset` |
| POST | `/api/environments/{environment_id}/sleep/` | Put a staging or development environment to sleep |
| POST | `/api/environments/{environment_id}/wake/` | Wake it |
| POST | `/api/environments/{environment_id}/copy-data/` | Replaces this staging or development environment's data with a copy of another environment of the same project |
| POST | `/api/environments/{environment_id}/restart/` | Start the app again without building, with the variables and domains it has now |
| GET | `/api/environments/{environment_id}/dns-info/` | What to put at the DNS provider for this environment: the free address (CNAME target) and the server's address (A record) |
| POST | `/api/environments/{environment_id}/keep-awake/` | POST {value: true\|false}: never put this staging or development to sleep (or allow it again) |
| POST | `/api/environments/{environment_id}/branch/` | POST {branch}: point a staging or development environment at another branch that exists on GitHub |
| POST | `/api/environments/{environment_id}/domains/{domain_id}/verify/` | Really check that the custom domain's DNS points at this platform |
| POST | `/api/environments/{environment_id}/deploy/` | The branch's newest commit, or the one asked for |
| POST | `/api/environments/{environment_id}/connect/` | The address of the running app, to open it |
| POST | `/api/environments/{environment_id}/refresh-from-production/` | Replace this staging's data with a copy of production, with e-mail and scheduled jobs off |
| POST | `/api/environments/{environment_id}/move/` | Turn a development environment into a staging one, or back |
| POST | `/api/environments/{environment_id}/merge/` | Merge this environment's branch into another one, with a merge commit or a rebase |
| GET | `/api/environments/{environment_id}/logs/` | Lines of the running app. `?range=` 1h to 30d, `?level=` warning or error |
| GET | `/api/environments/{environment_id}/metrics/` | CPU, memory, disk and requests now |
| GET | `/api/environments/{environment_id}/metrics/history/` | The same over time, for the charts |
| GET | `/api/environments/{environment_id}/metrics/slow-routes/` | The slowest addresses of the app |
| GET | `/api/environments/{environment_id}/shell/connect/` | The ssh command for this environment |
| POST | `/api/environments/{environment_id}/shell/ticket/` | A one-time ticket for the terminal in the browser |
| GET, POST | `/api/environments/{environment_id}/secrets/` | Environment variables. Values of secrets are never returned |
| DELETE | `/api/environments/{environment_id}/secrets/{secret_id}/` | Remove a variable |
| GET, POST | `/api/environments/{environment_id}/backups/` | The backups. POST makes one now |
| GET, POST, PUT | `/api/environments/{environment_id}/backups/upload/` | Upload a big dump in pieces, so a dropped connection costs one piece and not the whole file |
| GET, POST, PUT | `/api/environments/{environment_id}/backups/upload/{upload_id}/` | Upload a big dump in pieces, so a dropped connection costs one piece and not the whole file |
| GET, POST, PUT | `/api/environments/{environment_id}/backups/upload/{upload_id}/finish/` | The last piece has arrived: check the file |
| POST | `/api/environments/{environment_id}/backups/inspect-import/` | Look into a database file before importing it: kind, version, edition |
| POST | `/api/environments/{environment_id}/backups/import-to-production/request/` | E-mail the owner a code to import into production |
| POST | `/api/environments/{environment_id}/backups/import-execute/` | Import the file. Production needs the code |
| GET, POST | `/api/environments/backup-access/{project_id}/` | Is the Backups tab open to me, and what happened to my requests |
| GET | `/api/environments/backups/{backup_id}/download/` | The backup as a zip anyone can open |
| POST | `/api/environments/backups/{backup_id}/restore-to-staging/` | Restore a backup into a staging environment |
| POST | `/api/environments/backups/{backup_id}/restore-to-production/request/` | E-mail the owner a code to restore production |
| POST | `/api/environments/backups/{backup_id}/restore-to-production/confirm/` | Restore production with the code and the typed confirmation |
| GET, POST | `/api/environments/{environment_id}/domains/` | The free address and the customer's own domains. POST adds one |
| DELETE | `/api/environments/{environment_id}/domains/{domain_id}/` | Remove a domain. The free address stays |
| POST | `/api/environments/{environment_id}/domains/{domain_id}/ssl/` | Upload a certificate instead of the free one |
| POST | `/api/environments/{environment_id}/domains/{domain_id}/ssl/reset/` | Drop the uploaded certificate and go back to automatic SSL |

## Support

| Method | Address | What it does |
|---|---|---|
| GET, POST | `/api/support/tickets/` | My tickets. POST opens one with its first message |
| GET | `/api/support/tickets/{ticket_id}/` | A ticket with its messages |
| POST | `/api/support/tickets/{ticket_id}/reply/` | Answer in a ticket, with files |
| GET | `/api/support/attachments/{attachment_id}/` | A file of a ticket, for its owner and staff |
| POST | `/api/support/tickets/{ticket_id}/rate/` | Rate the help on a closed ticket (changeable) |
| POST | `/api/support/tickets/{ticket_id}/close/` | Close it |

## Notifications

| Method | Address | What it does |
|---|---|---|
| GET | `/api/notifications/` | Notifications of every project I can see |
| GET, PUT | `/api/notifications/preferences/` | Which kinds are also e-mailed to me |
| GET | `/api/notifications/unread-count/` | For the dashboard bell badge, without fetching every notification's body |
| POST | `/api/notifications/read-all/` | Optionally scoped to ?project_id= |
| POST | `/api/notifications/{notification_id}/read/` | Mark one as read |

## Staff console (staff accounts only)

| Method | Address | What it does |
|---|---|---|
| GET | `/api/operator/overview/` | The numbers of the staff home page and the health list |
| GET | `/api/operator/users/` | Customers, with search |
| GET | `/api/operator/projects/` | Projects, with search |
| GET | `/api/operator/billing/` | Subscriptions and income |
| GET | `/api/operator/servers/` | Servers with capacity and what runs there |
| GET | `/api/operator/audit/` | The audit log |
| GET | `/api/operator/projects/{project_id}/` | Project detail |
| POST | `/api/operator/projects/{project_id}/env/{env_id}/size/` | POST {ram_mb, cpu}: give one environment its own size |
| POST | `/api/operator/projects/{project_id}/env/{env_id}/{action}/` | POST {action: start\|stop\|redeploy} on one environment of a project |
| POST | `/api/operator/projects/{project_id}/delete/request/` | Step 1 of deleting a customer's project |
| POST | `/api/operator/projects/{project_id}/delete/` | POST {project_name, code, reason}: step 2 and 3 |
| POST | `/api/operator/projects/{project_id}/trial/` | POST {days} extends a trial (or restarts the clock for an expired one) by 1 to 60 days |
| POST | `/api/operator/projects/{project_id}/impersonate/` | A one-time link that signs the staff member in as the project's owner (recorded in the audit log) |
| GET | `/api/operator/users/{user_id}/` | User detail |
| POST | `/api/operator/users/{user_id}/impersonate/` | A one-time link that signs the staff member in as this person (recorded) |
| GET, POST | `/api/operator/users/{user_id}/delete/` | GET says why an account cannot be deleted (empty = it can) |
| POST | `/api/operator/users/{user_id}/active/` | POST {active: true\|false} |
| GET | `/api/operator/payments/` | Bank transfers customers reported |
| POST | `/api/operator/payments/{payment_id}/{action}/` | POST approve, or reject with {note} |
| GET, POST | `/api/operator/notify/` | GET the log of what was sent |
| GET | `/api/operator/backup-requests/` | Customers who ask to see hidden backups |
| POST | `/api/operator/backup-requests/{request_id}/reply/` | POST {action: grant\|decline, reply}: grant gives the person every backup of the project for 30 days |
| GET, POST | `/api/operator/invoices/` | GET every invoice (card, bank transfer and the ones staff wrote) |
| GET | `/api/operator/invoices/export/` | All invoices as CSV |
| GET | `/api/operator/infrastructure/` | Regions with who serves them and what runs there, cloud accounts, DNS, and per-server usage over time from the recorded samples |
| POST | `/api/operator/servers/{server_id}/power/` | POST {on, force}: switch a cloud server on or off at the provider |
| POST | `/api/operator/servers/{server_id}/region/` | POST {region}: which region customers see this server in |
| POST | `/api/operator/servers/{server_id}/{action}/` | Stop or allow new projects here, free disk space, or read its load now |
| GET, POST | `/api/operator/dns/` | GET the records this platform made |
| GET | `/api/operator/logs/` | GET ?process=&level=&q=: the platform's own newest log lines |
| GET, POST | `/api/operator/contact/` | GET messages from the website form |
| GET, POST | `/api/operator/contact/{message_id}/` | GET messages from the website form |
| POST | `/api/operator/test-email/` | Send a test message to the signed-in staff member and show the real error if sending fails |
| POST | `/api/operator/projects/{project_id}/version/` | POST {stack_version}: move a project to another version of its own stack (not Odoo: a database cannot just change major version) |
| GET | `/api/operator/tickets/` | Tickets of all customers |
| GET | `/api/operator/tickets/{ticket_id}/` | A ticket with its messages |
| POST | `/api/operator/tickets/{ticket_id}/reply/` | POST {body, close}: answer a ticket |
| POST | `/api/operator/tickets/{ticket_id}/assign/` | POST {assigned_to}: an e-mail of a staff member, "me", or "" to unassign |

## Webhooks (checked by signature)

| Method | Address | What it does |
|---|---|---|
| POST | `/api/webhooks/github/` | Pushes, installations and repository changes from GitHub |
| POST | `/api/webhooks/{provider}/` | Payment messages. `stripe` is the provider that is built in |

## Health

| Method | Address | What it does |
|---|---|---|
| GET | `/api/healthz/` | Answers while the web process works |

## Link previews

| Method | Address | What it does |
|---|---|---|
| GET | `/api/page-head/` | Title, description and share picture of a public page as HTML, put into the page by the web server |

<!-- /generated -->
