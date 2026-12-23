"""Who may do what on a project. One table: the Team tab shows it, and the permission checks use the same role lists, so the page cannot drift from what is enforced.

Roles, strongest first: Owner, Manager (a co-owner with less), Admin, Developer, Tester, Billing, Viewer."""

ROLES = [
    ("owner", "Owner", "Full control, including money, production data and deleting the project."),
    ("manager", "Manager", "A co-owner with less: runs the project, gets billing, and can invite people below Manager. Never touches production data, the repository settings or deleting the project. Only the Owner makes a Manager."),
    ("admin", "Admin", "Runs the project day to day: deploys, domains, variables, team and backups. No production data restore."),
    ("developer", "Developer", "Ships code: deploy and terminal on staging and development, and variables there."),
    ("tester", "Tester", "Looks at status, deployments, logs and metrics."),
    ("billing_viewer", "Billing", "Sees the project and its billing, plus logs."),
    ("viewer", "Viewer", "Read-only: status, logs and monitoring."),
]

_ALL = {r for r, _, _ in ROLES}
_TOP = {"owner", "manager", "admin"}

# (what the person can do, roles that can, a note shown under it)
CAPABILITIES = [
    ("Deploy, rebuild and redeploy production", _TOP, "A safety backup of production is taken first."),
    ("Deploy and rebuild staging and development", _TOP | {"developer"}, "When the Owner limits staging changes, only the people they chose."),
    ("Terminal on production", _TOP, "Recorded in the audit log."),
    ("Terminal on staging and development", _TOP | {"developer"}, "A restricted shell as the app user."),
    ("Variables and secrets", _TOP, "A developer manages non-production variables."),
    ("Domains and HTTPS", _TOP, ""),
    ("Invite people and change roles", _TOP, "Only the Owner makes a Manager."),
    ("Merge code into production (drag staging onto production)", _TOP, ""),
    ("Repository, token, Enterprise source and project name", {"owner"}, "Owner only."),
    ("Create backups, download them, restore to staging", _TOP, "Hidden backups need access from the platform team."),
    ("Restore or import a database into production", {"owner"}, "Also needs an emailed code and a typed phrase."),
    ("Copy production data into another environment", {"owner"}, "The copy has its e-mail and scheduled jobs switched off."),
    ("Plan, add-ons, payments and invoices", _TOP, "A Billing person can see them."),
    ("See billing and invoices", _TOP | {"billing_viewer"}, ""),
    ("Delete the project", {"owner"}, "Needs an emailed code and the project name typed."),
    ("View logs", _ALL, ""),
    ("View monitoring", _ALL - {"billing_viewer"}, ""),
]

# The lists the permission checks use
ADMIN_ROLES = ("owner", "manager", "admin")
PRODUCTION_DATA_ROLES = ("owner",)
WRITE_ROLES = ("owner", "manager", "admin", "developer")


def build() -> dict:
    return {
        "roles": [{"key": k, "label": label, "summary": summary} for k, label, summary in ROLES],
        "capabilities": [{"label": label, "note": note, "roles": [k for k, _, _ in ROLES if k in who]} for label, who, note in CAPABILITIES],
    }
