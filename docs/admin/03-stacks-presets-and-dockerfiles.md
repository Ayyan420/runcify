# Stacks, presets and Dockerfiles

Every stack is its own entry in **Stack configuration**, so each can have its own versions, default database, template repository and plans.

| Stack | Versions | Default database | How it runs |
|---|---|---|---|
| Node.js | 18, 20, 22 | none | Install, build and start commands; or a static site (output directory, no start command). |
| Django | 4.2 to 5.2 | PostgreSQL | Gunicorn, migrations on every deploy, optional worker and scheduler. |
| FastAPI | Python 3.12, 3.13 | PostgreSQL | Uvicorn. |
| Flask | Python 3.12, 3.13 | PostgreSQL | Gunicorn. |
| Odoo | 17, 18, 19, 20 (Community or Enterprise) | PostgreSQL | The Odoo image plus your addons. |
| Dockerfile | any | none | Your own Dockerfile. |

## What customers see when they create a project

The form changes with the stack. After choosing a stack the customer gets a **settings section for that stack only**, with the fields that matter for it and the rest behind an "Advanced" fold:

- **Node.js**: framework presets (Next.js, NestJS, React/Vite, Vue/Vite, Angular, Nuxt, SvelteKit, Express), install, build, start and output directory.
- **Django**: presets (Gunicorn, Celery worker and beat, Channels/ASGI, collectstatic), start, migration, worker and scheduler commands.
- **FastAPI and Flask**: Uvicorn or Gunicorn presets, with optional Celery.
- **Dockerfile**: Dockerfile path, build context, port and health check path.
- **Odoo**: edition (Community or Enterprise), addons paths, filestore path, module update policy.

A preset only fills in the commands; the customer can edit every field. To add a preset for your own users, edit `PRESETS` in `frontend/src/pages/CreateProjectPage.tsx`.

## Static sites

A Node project with an **output directory** and **no start command** is built once and served as static files (React, Vue, Angular and similar). Give a start command to run a server instead (Next.js, NestJS, Express).

## Bring your own Dockerfile

Choose the Dockerfile stack and set:
- **Dockerfile path** (default `Dockerfile`) and **build context** (default `.`) inside the repository.
- **Root directory** for monorepos (an advanced field).
- **App port**: the port your container listens on.
- **Health check path**: a new version must answer here before traffic moves to it. If it fails, the old version keeps running.

A persistent `/data` volume survives every deploy. Environment variables and secrets are injected at run time and kept encrypted. Private repositories work through the GitHub App; no keys to paste.

## Odoo Enterprise

Odoo publishes no Enterprise image, so the Enterprise addons are fetched when your app is built and added in a second image layer. The token is sent in one HTTP header of the `git` call and is never in the image or the logs.

Set it up under **Odoo Enterprise source**:
- **Our repository**: a private repository with one branch per version (`17.0`, `18.0`, ...) and the modules, including `web_enterprise`, directly at the root. Give a read-only token. Ask Odoo whether you may host Enterprise for customers from your own copy.
- **The customer's own repository**: you hold no Enterprise code; each project brings its own repository, branch and token (set in the project's Settings).
- **Both**: the project's own repository when set, otherwise yours.

"Test the connection" checks every Odoo version. A branch without `web_enterprise` at its root fails the deploy with a plain message.

Customers pick **Community** or **Enterprise** when they create the project and confirm they hold a subscription. A database from one edition can never be restored into a project of the other edition.

## Adding a new stack

1. Add it in **Stack configuration** (label, versions, default database, template repository).
2. If the platform cannot build it from a Dockerfile alone, add a branch to `_generate_dockerfile` in `backend/deployment_engine/docker_engine.py`.
3. Add a settings profile in `STACK_PROFILES` (and presets) in `CreateProjectPage.tsx`.
4. Add a plan that lists the stack, or use an "any stack" plan.
