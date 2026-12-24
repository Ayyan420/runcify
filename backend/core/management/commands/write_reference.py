"""Writes the lists in docs/dev/03-data-model.md and docs/dev/04-api-reference.md from the code. core/test_reference.py fails when they are out of date."""
import inspect
import re
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.urls import get_resolver

DOCS = Path(settings.BASE_DIR).parent / "docs" / "dev"
START, END = "<!-- generated: python manage.py write_reference -->", "<!-- /generated -->"
OUR_APPS = ["accounts", "workspaces", "projects", "github_integration", "environments", "billing", "infrastructure", "branding", "notifications", "support", "audit", "core"]
SECTIONS = {
    "auth": "Sign-in and account", "github": "GitHub", "branding": "Public site and catalog", "billing": "Billing", "infrastructure": "Regions", "projects": "Projects and teams",
    "environments": "Environments", "support": "Support", "notifications": "Notifications", "operator": "Staff console (staff accounts only)", "webhooks": "Webhooks (checked by signature)", "healthz": "Health", "page-head": "Link previews",
}
# Plain words where the docstring speaks to programmers. Keys are addresses (without /api) or table names.
PLAIN = {
    "/auth/signup/": "Create an account and its workspace, and send the confirmation e-mail",
    "/auth/verify-email/": "Confirm the address with the token from the e-mail",
    "/auth/login/": "E-mail and password (and the two-factor code when it is on) for an access and a refresh token",
    "/auth/refresh/": "A new access token for a refresh token",
    "/auth/forgot-password/": "E-mail a link to choose a new password",
    "/auth/reset-password/": "Set a new password with the token from that e-mail",
    "/auth/google/": "Sign in or sign up with a Google ID token",
    "/auth/github/": "Sign in or sign up with a GitHub code and state. Only a verified GitHub address counts",
    "/auth/email-otp/request/": "E-mail a 6-digit sign-in code",
    "/auth/email-otp/verify/": "Sign in with that code",
    "/auth/impersonate/exchange/": "Second half of a staff member signing in as a customer: the one-time code for a limited token",
    "/auth/me/": "The signed-in person: name, workspace and what they may do. PATCH changes the name",
    "/auth/change-password/": "Change the password. Ends the other sessions",
    "/auth/ssh-keys/": "Public keys for the SSH terminal",
    "/auth/ssh-keys/{pk}/": "Remove a key",
    "/github/install-url/": "Where to install the GitHub App",
    "/github/oauth-url/": "Where to sign in at GitHub. Carries a one-time state",
    "/github/templates/": "Starter repositories per stack, for a new repository",
    "/github/create-repo/": "Create a repository from a starter in the person's account or organization",
    "/branding/": "Public. Name, logo, colours, texts and which sign-in buttons to show",
    "/branding/contact/": "Public. The contact form of the website",
    "/billing/plans/": "Public. The plans, with `?stack=` for one stack",
    "/billing/subscriptions/{subscription_id}/checkout/": "The address of a page to pay by card",
    "/billing/subscriptions/{subscription_id}/manual-quote/": "What a bank transfer for some months costs",
    "/billing/subscriptions/{subscription_id}/change-plan/": "Move to another plan. Refused when the project uses more than that plan allows",
    "/billing/subscriptions/{subscription_id}/add-ons/": "Extra memory, storage and staging on top of the plan",
    "/billing/manual/payments/{payment_id}/cancel/": "Withdraw a transfer that staff have not looked at yet",
    "/billing/custom-invoices/{invoice_id}/pdf/": "The invoice as a PDF",
    "/billing/custom-invoices/{invoice_id}/receipt/": "The receipt as a PDF, once it is paid",
    "/billing/invoices/{invoice_id}/pdf/": "The invoice as a PDF",
    "/infrastructure/regions/": "The regions a project can be created in, with the free capacity",
    "/projects/": "Your projects. POST creates one: stack, version, database, repository, plan, period, region",
    "/projects/{pk}/": "One project. DELETE needs the project name and the e-mailed code",
    "/projects/roles/{role_id}/": "Change or remove a named role",
    "/projects/{project_id}/environments/": "Production, staging and development of a project",
    "/projects/{project_id}/environments/development/": "Create a development environment for a branch. It starts empty",
    "/projects/{project_id}/members/": "The people of the project and their roles",
    "/projects/{project_id}/runtime-config/": "Install, build, start, migrate, worker and scheduler commands, port, health path, folders",
    "/projects/{project_id}/invitations/": "Open invitations. POST invites an address with a role",
    "/projects/invitations/accept/": "Join a project with the token from the e-mail",
    "/projects/{project_id}/staging-access/": "Who may change staging and development environments",
    "/projects/{project_id}/webhooks/{webhook_id}/test/": "Send a test message to it",
    "/projects/{project_id}/github-users/": "Find a GitHub user by name",
    "/environments/{environment_id}/": "Delete a staging or development environment. Production goes only with the project",
    "/environments/{environment_id}/deployments/": "The deployments, newest first. `?status=` and `?q=` (commit, message, author)",
    "/environments/{environment_id}/uptime/": "Uptime checks and their percentage",
    "/environments/{environment_id}/alert-rules/": "Alert rules: a value, a limit and for how long",
    "/environments/{environment_id}/alert-rules/{rule_id}/": "Remove an alert rule",
    "/environments/{environment_id}/sleep/": "Put a staging or development environment to sleep",
    "/environments/{environment_id}/wake/": "Wake it",
    "/environments/{environment_id}/connect/": "The address of the running app, to open it",
    "/environments/{environment_id}/refresh-from-production/": "Replace this staging's data with a copy of production, with e-mail and scheduled jobs off",
    "/environments/{environment_id}/move/": "Turn a development environment into a staging one, or back",
    "/environments/{environment_id}/merge/": "Merge this environment's branch into another one, with a merge commit or a rebase",
    "/environments/{environment_id}/logs/": "Lines of the running app. `?range=` 1h to 30d, `?level=` warning or error",
    "/environments/{environment_id}/metrics/": "CPU, memory, disk and requests now",
    "/environments/{environment_id}/metrics/history/": "The same over time, for the charts",
    "/environments/{environment_id}/metrics/slow-routes/": "The slowest addresses of the app",
    "/environments/{environment_id}/shell/connect/": "The ssh command for this environment",
    "/environments/{environment_id}/shell/ticket/": "A one-time ticket for the terminal in the browser",
    "/environments/{environment_id}/secrets/": "Environment variables. Values of secrets are never returned",
    "/environments/{environment_id}/secrets/{secret_id}/": "Remove a variable",
    "/environments/{environment_id}/domains/": "The free address and the customer's own domains. POST adds one",
    "/environments/{environment_id}/domains/{domain_id}/": "Remove a domain. The free address stays",
    "/environments/{environment_id}/domains/{domain_id}/ssl/": "Upload a certificate instead of the free one",
    "/environments/{environment_id}/backups/": "The backups. POST makes one now",
    "/environments/{environment_id}/backups/upload/{upload_id}/finish/": "The last piece has arrived: check the file",
    "/environments/{environment_id}/backups/inspect-import/": "Look into a database file before importing it: kind, version, edition",
    "/environments/{environment_id}/backups/import-to-production/request/": "E-mail the owner a code to import into production",
    "/environments/{environment_id}/backups/import-execute/": "Import the file. Production needs the code",
    "/environments/backups/{backup_id}/download/": "The backup as a zip anyone can open",
    "/environments/backups/{backup_id}/restore-to-staging/": "Restore a backup into a staging environment",
    "/environments/backups/{backup_id}/restore-to-production/request/": "E-mail the owner a code to restore production",
    "/environments/backups/{backup_id}/restore-to-production/confirm/": "Restore production with the code and the typed confirmation",
    "/support/tickets/": "My tickets. POST opens one with its first message",
    "/support/tickets/{ticket_id}/": "A ticket with its messages",
    "/support/tickets/{ticket_id}/reply/": "Answer in a ticket, with files",
    "/support/tickets/{ticket_id}/close/": "Close it",
    "/support/attachments/{attachment_id}/": "A file of a ticket, for its owner and staff",
    "/notifications/": "Notifications of every project I can see",
    "/notifications/preferences/": "Which kinds are also e-mailed to me",
    "/notifications/{notification_id}/read/": "Mark one as read",
    "/operator/overview/": "The numbers of the staff home page and the health list",
    "/operator/users/": "Customers, with search",
    "/operator/projects/": "Projects, with search",
    "/operator/billing/": "Subscriptions and income",
    "/operator/servers/": "Servers with capacity and what runs there",
    "/operator/audit/": "The audit log",
    "/operator/users/{user_id}/impersonate/": "A one-time link that signs the staff member in as this person (recorded)",
    "/operator/payments/": "Bank transfers customers reported",
    "/operator/backup-requests/": "Customers who ask to see hidden backups",
    "/operator/invoices/export/": "All invoices as CSV",
    "/operator/tickets/": "Tickets of all customers",
    "/operator/tickets/{ticket_id}/": "A ticket with its messages",
    "/webhooks/github/": "Pushes, installations and repository changes from GitHub",
    "/webhooks/{provider}/": "Payment messages. `stripe` is the provider that is built in",
    "/healthz/": "Answers while the web process works",
    "/page-head/": "Title, description and share picture of a public page as HTML, put into the page by the web server",
    "User": "A person who can sign in", "SSHPublicKey": "A key for the SSH terminal", "TwoFactor": "The authenticator app of an account, with recovery codes",
    "Workspace": "The home of a customer's projects. Each account owns one", "DeletedProject": "Projects that were deleted (a view for staff, no table of its own)",
    "GitHubInstallation": "The repository of a project, and the GitHub App installation that gives access to it", "Project": "An app with its stack, version, database and region",
    "ProjectInvitation": "An invitation by e-mail that is not accepted yet", "ProjectMember": "A person in a project, with a role",
    "AlertRule": "A limit a customer set, for example CPU above 90% for 10 minutes", "BackupRecord": "One backup: where it is, its size and checksum, and when it was last read back",
    "Deployment": "One build and start of a commit. Never changed afterwards", "Domain": "An address of an environment: the free one, or the customer's own",
    "Environment": "A running copy of a project: production, staging or development, with its branch and server", "Secret": "An encrypted environment variable",
    "Invoice": "A card or bank payment of a subscription, as the customer sees it", "Plan": "What customers buy: sizes, limits, backups and price", "Subscription": "The plan of a project, its state and its add-ons",
    "ProcessedWebhookEvent": "Payment messages that were handled, so that one that arrives twice does nothing",
    "CloudProviderAccount": "An account at Linode, Hetzner, AWS or Contabo", "IntegrationCredential": "An encrypted key for an outside service",
    "Server": "A machine that runs customers' apps", "ServerProvisionRequest": "The order of a cloud server and how far it is",
    "BrandConfig": "Name, logo, colours and texts of your brand (one row)", "PlatformConfig": "The switches and limits of the platform (one row)", "StackConfig": "The stacks and versions customers can pick",
    "EmailConfig": "How the platform sends e-mail (one row)", "Notification": "A message about a project, shown in the console and optionally e-mailed", "TeamMember": "A person on the public team section",
    "PlatformBackupRecord": "A backup of the platform's own database", "AuditEvent": "Who did what, and when",
}
VERBS = ("get", "post", "put", "patch", "delete")


def words(name: str) -> str:
    """OperatorTicketListView -> Operator ticket list"""
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+", re.sub(r"(API)?View$", "", name.strip("_")))
    return " ".join([parts[0], *[p if p.isupper() else p.lower() for p in parts[1:]]]) if parts else name


def summary(cls) -> str:
    """The first sentence of the docstring, without the address it repeats and without references to files."""
    text = " ".join((cls.__dict__.get("__doc__") or "").split("\n\n")[0].split())
    text = re.sub(r"\(?docs/dev/[\w./-]+(?:'s)?(?: \+ docs/dev/[\w./-]+)?\)?[:,.]?\s*", "", text)
    text = re.sub(r"^(?:(?:GET|POST|PUT|PATCH|DELETE)(?:\s*[,/]\s*(?:GET|POST|PUT|PATCH|DELETE))*\s+)?/?[\w<>{}/?=&.-]*/[\w<>{}/?=&.|-]*\s*(?:with |and |\.\.\.|\{[^}]*\}|\([^)]*\)|\S*/\S*|\s)*(?:--|:)\s*", "", text)
    text = re.sub(r"^(?:GET|POST) ?: ", "", text)
    text = re.split(r"(?<=[a-z0-9)\]}])\.(?:\s|$)|\s--\s", text)[0].strip(" -:.")
    if len(text) > 220:
        text = text[:220].rsplit(" ", 1)[0] + " …"
    return (text[:1].upper() + text[1:]) if len(text) > 8 else ""


def cell(text: str) -> str:
    return re.sub(r"([<|])", r"\\\1", text)


def endpoints():
    def walk(patterns, prefix=""):
        for item in patterns:
            path = prefix + str(item.pattern)
            if hasattr(item, "url_patterns"):
                yield from walk(item.url_patterns, path)
            elif path.startswith("api/") and "format" not in path:
                yield path, item.callback

    for path, view in walk(get_resolver().url_patterns):
        cls = getattr(view, "cls", None) or getattr(view, "view_class", None)
        path = re.sub(r"<(?:\w+:)?(\w+)>", r"{\1}", path)
        yield path.split("/")[1], "/" + path, ", ".join(v.upper() for v in VERBS if cls and hasattr(cls, v)) or "GET", PLAIN.get("/" + path.split("/", 1)[1]) or summary(cls) or words(cls.__name__)


def api_lists() -> str:
    found: dict = {}
    for section, path, verbs, text in endpoints():
        found.setdefault(section, []).append(f"| {verbs} | `{path}` | {cell(text)} |")
    out = []
    for key in [*SECTIONS, *sorted(set(found) - set(SECTIONS))]:
        if key in found:
            out += [f"## {SECTIONS.get(key, key)}", "", "| Method | Address | What it does |", "|---|---|---|", *found[key], ""]
    return "\n".join(out)


def model_lists() -> str:
    out = []
    for label in OUR_APPS:
        rows = []
        for model in sorted(apps.get_app_config(label).get_models(), key=lambda m: m.__name__):
            fields = [f"{f.name} → {f.related_model.__name__}" if f.related_model else f.name for f in model._meta.fields if f.name not in ("id", "created_at", "updated_at", "deleted_at")]
            text = PLAIN.get(model.__name__) or ("" if inspect.cleandoc(model.__doc__ or "").startswith(f"{model.__name__}(") else summary(model))
            rows.append(f"| {model.__name__} | {cell(text or str(model._meta.verbose_name).capitalize())} | {', '.join(fields)} |")
        if rows:
            out += [f"### {label}", "", "| Table | What it holds | Fields |", "|---|---|---|", *rows, ""]
    return "\n".join(out)


def pages() -> dict:
    """{file: its text with the lists brought up to date}"""
    result = {}
    for name, lists in (("03-data-model.md", model_lists), ("04-api-reference.md", api_lists)):
        path = DOCS / name
        before, rest = path.read_text().split(START, 1)
        result[path] = before + START + "\n\n" + lists() + "\n" + END + rest.split(END, 1)[1]
    return result


class Command(BaseCommand):
    help = "Bring the lists in the data model and API pages of the documentation up to date with the code."

    def handle(self, *args, **options):
        for path, text in pages().items():
            path.write_text(text)
            self.stdout.write(f"Written: {path}")
