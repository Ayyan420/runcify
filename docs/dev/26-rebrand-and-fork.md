# Run it under your own name

Everyone can run this product under their own name. Two levels:

## 1. Rename it without touching code (most people)

After `python manage.py setup_runcify --admin-email you@example.com`:

    python manage.py rebrand --name "Acme Cloud" --support-email help@acme.test --domain apps.acme.test --color "#0EA5E9" --dry-run
    python manage.py rebrand --name "Acme Cloud" --support-email help@acme.test --domain apps.acme.test --color "#0EA5E9"

This sets the brand and replaces the old name inside the home page headline, feature cards, FAQ, comparison rows, SEO texts and the
e-mail "from" name. Everything else is edited in the admin: logo and favicon (Brand config), prices (Plans), legal pages (Pages),
payment details (Manual payment methods), social links, team. E-mail subjects, PDFs, the authenticator app name, the page title,
canonical link and share tags all follow the product name and your domain, so nothing says Runcify to your customers.

## 2. A real fork (change code names too)

The code, folders, command names (`setup_runcify`), Docker volume and network names (`runcify-proxy`, `runcify_*`) and developer docs
still say Runcify. They are never shown to customers. To rename them: search and replace `runcify` and `Runcify` across the repo
(skip `*.lock` and `node_modules`), rename `backend/runcify/` and the `setup_runcify` command file, then change `DJANGO_SETTINGS_MODULE`,
`DOCKER_PROXY_NETWORK` and the compose service names together, and run the tests. Already-running installs must keep the old volume names
or migrate the data first.

Licence: keep the licence file and notices when you redistribute.
