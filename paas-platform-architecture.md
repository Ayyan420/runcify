You can build this, and you can start without Kubernetes. My recommendation is a Django-based customer platform and internal management panel, with Docker applications deployed through an existing deployment
  engine.

  Your draft covers the right features. I would change the implementation order and several infrastructure assumptions so you can launch sooner without creating expensive problems later.

  The first product should be an Odoo-focused hosting platform that also supports Node and Python applications. Keep the architecture open for all your requested stacks, but release them as tested templates.

  1. The technology I recommend

   Part                          Recommended choice                          Purpose
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Customer dashboard            React + TypeScript                          Projects, branches, logs, billing, settings
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Platform backend              Django + Django REST Framework              Accounts, permissions, projects, subscriptions
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Internal management           Separate Django Admin service               Customers, plans, payments, server inventory
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Platform database             PostgreSQL                                  Durable business and deployment records
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Background jobs               Celery + Redis                              Deployments, backups, expiry, reconciliation
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Deployment engine             Coolify behind your backend                 Reuse container deployment and server management
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Application runtime           Docker on independent servers               Run customer applications
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Routing                       Traefik                                     Route domains to the correct application
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   General application builds    Railpack or controlled Dockerfile builds    Turn repositories into images
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Monitoring                    Prometheus + Grafana                        Metrics and alerts
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Logs                          Grafana Alloy + Loki                        Collect and retain application logs
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Backups                       Encrypted external object storage           Recover databases and uploaded files
  ────────────────────────────  ──────────────────────────────────────────  ──────────────────────────────────────────────────
   Server setup                  Ansible                                     Repeatable installation and configuration

  Django fits because most of your custom work is accounts, permissions, subscriptions, workflows, and reporting. Django Admin is specifically intended for internal management tools. Django documentation

  Two updates to your draft: Nixpacks now recommends Railpack as its replacement, and Promtail reached end of life in March 2026. Start with Railpack and Alloy. Nixpacks, Railpack, Grafana

  2. Reuse the deployment engine, build your business product

  Building every Docker operation, deployment recovery mechanism, certificate workflow, and remote-server integration yourself would slow you down considerably.

  My first choice for your prototype is Coolify, managed privately behind your Django backend. It already supports Docker applications, Git integration, and multiple servers. Its documented architecture
  separates the coordinating instance from servers running applications. Coolify applications, architecture

  Your customers would only see your MySH interface. Your backend decides whether they can deploy, which resources they receive, and which engine operations are allowed.

  Before committing, run a small technical evaluation covering:

  - Creating and updating applications through its API.
  - Enforcing resource limits and retrieving logs.
  - Odoo database and filestore handling.
  - Recovering from interrupted operations.
  - Relevant license and branding conditions.

  Dokploy is another candidate worth evaluating; it documents separate deployment and build servers. Choose one engine after that test, rather than integrating both. Dokploy remote servers

  Put engine-specific code behind a small adapter, such as deploy, stop, inspect, and stream_logs. Your subscription and project models should remain your own.

  3. Separate the customer and operations interfaces, with clear ownership

  I agree with having a separate internal system. However, separate repositories and databases alone do not guarantee security.

  Use one source repository initially if that is easier, containing separately deployed services:

  Customer dashboard
         │
         ▼
  MySH API ───────────────► Deployment jobs ──► Private deployment engine
         ▲                                             │
         │ scoped internal API                         ▼
  Internal Django Admin                         Application servers
         │
         ▼
  Billing / customer-management database

  Define ownership clearly:

   Information                                                 Authoritative system
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Customer billing profile, plans, subscriptions, invoices    Internal management
  ──────────────────────────────────────────────────────────  ───────────────────────────
   Projects, environments, deployments, domains                MySH
  ──────────────────────────────────────────────────────────  ───────────────────────────
   Actual containers and server health                         Deployment infrastructure
  ──────────────────────────────────────────────────────────  ───────────────────────────
   Application business data                                   Each customer environment

  The internal panel retrieves project information through an authenticated API. MySH receives subscription entitlements through an internal API/event flow.

  Avoid keeping two independently editable copies of the same subscription.

  Protect the staff panel with separate staff accounts, MFA, and private access. Customer permissions must be checked on every API request, including logs, backups, and shell sessions.

  4. The customer deployment flow

  The flow should be:

  1. Sign up and verify email.
  2. Create a workspace or organization.
  3. Click “Deploy project.”
  4. Connect a GitHub App and select an authorized repository.
  5. Choose the stack and version.
  6. Configure branch mappings.
  7. Select an available region and project plan.
  8. Choose monthly payment, annual payment, or an eligible 30-day trial.
  9. Complete payment or activate the trial.
  10. Provision production and staging.
  11. Display the deployment progress and application URL.

  Use GitHub App installation tokens with repository-scoped permissions. Request write access only for features that need it, such as creating branches or commits. GitHub installation authentication

  Each project has its own repository connection and subscription. One customer can therefore have three projects on three different plans.

  Creating a staging environment does not necessarily require creating a Git branch automatically. Let the customer map an existing branch or explicitly choose “Create staging branch.”

  5. Production, staging, and development

  Use this structure:

  Workspace
  └── Project: Customer ERP
      ├── Subscription: Odoo Business / annual
      ├── GitHub repository
      ├── Production → main
      ├── Staging → staging
      └── Development → selected branches or pull requests

  Every environment gets separate application configuration, credentials, storage, and database where required.

  Production and one staging environment are included by default. Additional staging environments are paid extras. Development environments are created only for selected branches or pull requests, with quotas
  and automatic expiry.

  Define whether staging stays running or sleeps when idle; that changes your costs substantially.

  The Odoo.sh pattern is a useful reference: production, staging, and development have different database and testing behavior. Promoting a branch transfers code; it does not merge staging business records into
  production. Odoo.sh branches

  6. Odoo needs its own deployment workflow

  Support Odoo Community 17, 18, and 19 through separately tested templates. Each template must pin compatible Odoo, Python, PostgreSQL, system dependencies, and image versions.

  Build the customer’s custom addons into an immutable application image. Record the Git commit and image digest for every deployment.

  Do not run -u all on every push. Instead:

  1. Build the image and validate dependencies.
  2. Test selected modules in a disposable environment.
  3. Determine whether database updates are required.
  4. Take a coordinated database and filestore backup.
  5. Enter maintenance mode when necessary.
  6. Run the approved module updates once.
  7. Start the application and run health checks.
  8. Record success or execute the appropriate recovery procedure.

  Code rollback and database rollback are different operations. A previous image might not work with an updated database, while restoring an older database can lose newer customer transactions.

  For the initial design, use a PostgreSQL container per Odoo environment with persistent storage and private credentials. It costs more than pooling everything, but makes environment ownership and recovery
  easier to understand.

  “Refresh staging from production” must copy the database and filestore, replace production secrets, and neutralize emails, scheduled jobs, payment integrations, and external callbacks before staging starts.

  Neutralization is not anonymization. Masking customer names, emails, and other personal information is an additional feature.

  Also, changing Odoo 17 to 19 is a migration project, not an image-version toggle.

  7. Supporting React, Node, Django, FastAPI, and Flask

  Use templates with common settings:

   Template              Customer configures
  ━━━━━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Static React/Vite     Build command and output directory
  ────────────────────  ──────────────────────────────────────────────
   Node/Next.js          Build command, start command, port
  ────────────────────  ──────────────────────────────────────────────
   Django                Dependencies, migration command, web process
  ────────────────────  ──────────────────────────────────────────────
   FastAPI/Flask         Dependencies, application entry point
  ────────────────────  ──────────────────────────────────────────────
   Generic Dockerfile    Build context, port, health check
  ────────────────────  ──────────────────────────────────────────────
   Odoo                  Version, addons paths, module update policy

  Framework detection should suggest settings; the user can correct them.

  A project may eventually contain several services: web, background worker, scheduler, PostgreSQL, and Redis. Account for that in your data model now, even if the first release offers only a few templates.

  An arbitrary customer Compose file must not be allowed to request host mounts, privileged containers, host networking, or the Docker socket.

  8. One big server and future regions

  One physical server gives you one physical region. You cannot provide genuine Germany, Singapore, and US hosting from that same machine.

  Start with independent deployment servers:

  Central MySH management
      ├── Germany
      │   ├── Server DE-01 → assigned projects
      │   └── Server DE-02 → assigned projects
      └── Singapore
          └── Server SG-01 → assigned projects

  Each project is assigned to a server in its selected region. When capacity runs low, provision another server and place new projects there.

  This model supports multiple servers without Kubernetes. Coolify documents that application domains must point to the appropriate deployment server. Coolify server documentation

  Use Ansible to install the runtime, routing, monitoring, firewall configuration, and registration credentials consistently. Track node health and available capacity centrally.

  Moving an existing stateful project requires a migration workflow: copy data, synchronize final changes during maintenance, validate, then switch routing. It does not move safely just because another server is
  available.

  For the first machine, a rough planning envelope is 16–32 CPU cores, 64–128 GB RAM, and redundant NVMe storage. This is not a purchasing recommendation or customer-capacity guarantee; validate against your
  actual Odoo workloads first.

  Prefer a small separate management server and external backups. If everything initially shares one physical server, isolate management and build workloads in VMs and accept that a hardware failure still
  affects everything.

  9. Isolation is essential for your public trial model

  Customers will upload executable code. Odoo addons are executable code too.

  Ordinary Docker containers share the host kernel; a separate network does not provide the same boundary as a separate VM. Docker’s security documentation highlights daemon access, container configuration,
  capabilities, and kernel protections as separate concerns. Docker security

  For an early invited-customer pilot, hardened containers may be a practical starting point. Before opening unrestricted public trials, use a reviewed isolation design—such as tenant VMs—and isolate builds from
  production.

  Enforce CPU, RAM, process, disk, build-time, and network limits. Disk quotas require filesystem/storage enforcement; showing “20 GB” in your dashboard does not enforce it.

  Deny customer workloads access to management networks and other tenants’ databases. Avoid exposing a shared backend network that accidentally lets customers reach neighboring applications.

  10. Plans, pricing, and the 30-day trial

  Make a plan a project bundle with explicit environment allocations.

  Example starting allocations for benchmarking—not universal application minimums:

   Workload                     Production allocation to test
  ━━━━━━━━━━━━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Static website               Shared static serving; separately limited builds
  ───────────────────────────  ──────────────────────────────────────────────────
   Small Node/Python service    1 vCPU, 1 GB RAM, storage as needed
  ───────────────────────────  ──────────────────────────────────────────────────
   Small Odoo deployment        2 vCPU, 4 GB RAM, 20 GB persistent storage

  For Odoo, clarify whether RAM includes PostgreSQL. Staging and build capacity must be budgeted separately.

  Workers should be constrained by a tested CPU/RAM profile. More workers do not automatically produce better performance.

  A project quote should include:

  Production resources
  + staging resources
  + extra persistent storage
  + backup retention
  + build allowance
  + bandwidth allowance
  + region adjustment
  = project subscription price

  Set an explicit annual price. Exact amounts require your server, payment-processing, storage, bandwidth, support, and margin assumptions.

  Payment activation must come from a verified provider event, not the browser’s checkout-success page. Process duplicate or delayed payment events safely, and reserve capacity before accepting a deployment
  order.

  Your requested trial policy can be:

  Trial active → day 30 expiry → application access stopped → data purge
           └── verified payment before expiry → paid subscription

  Display the exact expiry timestamp and deletion terms before trial activation. Send reminders and provide exports before expiry.

  At expiry, remove hosted containers, databases, files, secrets, and routing. Backup deletion follows the stated storage-retention policy; do not claim immediate deletion if copies remain in backup storage. The
  customer’s GitHub repository remains theirs and should not be deleted.

  Use a durable subscription state machine, and recheck paid status immediately before any purge to avoid payment-versus-deletion races. Paid subscription payment failures should have a separate policy from
  trial expiry.

  11. Logs, monitoring, backups, domains, and shell

  These belong in the core product:

   Feature    Expected behavior
  ━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Logs       Separate build, deployment, and runtime logs; live tail and search
  ─────────  ─────────────────────────────────────────────────────────────────────
   Metrics    CPU, RAM, storage, restarts, HTTP errors, response times
  ─────────  ─────────────────────────────────────────────────────────────────────
   Backups    Scheduled encrypted backups, retention, download, tested restore
  ─────────  ─────────────────────────────────────────────────────────────────────
   Domains    Default hostname, ownership verification, custom domain, TLS status
  ─────────  ─────────────────────────────────────────────────────────────────────
   Shell      Environment-scoped access, short sessions, authorization and audit
  ─────────  ─────────────────────────────────────────────────────────────────────
   Alerts     Deployment failure, downtime, low disk, failed backup, expiry

  Customer dashboards must only expose their own metrics and logs. Keep global Grafana and Loki access private.

  For Odoo, backup consistency between PostgreSQL and the filestore matters. Test restores into a separate environment regularly. Include platform configuration and the keys needed for recovery in your disaster-
  recovery plan.

  Use unique hostnames such as:

  erp-a81f-prod.apps.yourdomain.com
  erp-a81f-staging.apps.yourdomain.com

  Custom domains need ownership verification before binding, certificate issuance and renewal tracking, and cleanup when released. A shared server IP alone cannot identify which customer website the visitor
  wants.

  Shell access should enter the selected application environment, never the host. Apply non-root execution, session limits, and role checks. Terminal recording can contain secrets, and shell history is not a
  trustworthy record of every executed command.

  For browser code editing, use a separate development workspace that commits to GitHub. A runtime shell edit is temporary and should not silently become a production code change.

  12. Team permissions and your internal panel

  Use explicit role capabilities:

   Role              Typical access
  ━━━━━━━━━━━━━━━━  ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
   Owner             Billing, ownership, all environments, deletion
  ────────────────  ─────────────────────────────────────────────────────────────
   Admin             Project operations and team management
  ────────────────  ─────────────────────────────────────────────────────────────
   Developer         Development/staging deployments, logs, permitted shell
  ────────────────  ─────────────────────────────────────────────────────────────
   Tester            Staging/development application access and test information
  ────────────────  ─────────────────────────────────────────────────────────────
   Billing viewer    Subscription and invoices

  GitHub permissions and application permissions are separate. A MySH tester is not automatically an Odoo user; define an explicit application-login integration if you want one-click access.
  6. Expand capacity and regions. Automated server onboarding, placement, separate builders, migration tools, and later redundancy where customers need it.

