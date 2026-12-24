"""Find a setting by plain words. Each entry: what it is, words people would type, and the admin page that holds it.

    /admin/setup/find/?q=logo   ->  Brand configuration

Add an entry here when you add a setting that people will look for."""
from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render
from django.urls import NoReverseMatch, reverse

# (title, what it controls, keywords, admin url name)
INDEX = [
    ("Product name, logo, favicon, colour", "What customers see everywhere", "name brand logo favicon icon colour color theme product white label rebrand", "admin:branding_brandconfig_changelist"),
    ("Home page headline and text", "The big text on the public home page", "home page headline hero title subtitle text landing", "admin:branding_brandconfig_changelist"),
    ("Home page feature cards", "The grid of features on the home page", "feature cards features grid landing home", "admin:branding_featurecard_changelist"),
    ("Home page FAQ", "Questions and answers on the home page", "faq questions answers help home", "admin:branding_faqitem_changelist"),
    ("Comparison table", "How you compare with other products", "comparison compare table competitors odoo.sh heroku", "admin:branding_comparisonrow_changelist"),
    ("Footer links", "The columns of links at the bottom of every public page", "footer links columns bottom menu", "admin:branding_footerlink_changelist"),
    ("Social links", "X, GitHub, LinkedIn and other icons", "social links twitter x github linkedin facebook youtube instagram discord", "admin:branding_sociallink_changelist"),
    ("Team members", "The people shown on the home page, with photos", "team members people photo about us", "admin:branding_teammember_changelist"),
    ("SEO and link previews", "Search title, description, keywords, share image, X handle", "seo search google title description keywords share image og open graph twitter preview", "admin:branding_brandconfig_changelist"),
    ("Terms of Service and Privacy Policy", "Your legal text", "terms privacy legal policy gdpr conditions", "admin:branding_brandconfig_changelist"),
    ("Support email", "Where customers and alerts write to", "support email contact address help reply", "admin:branding_brandconfig_changelist"),
    ("Outgoing email (SMTP, Gmail, Microsoft)", "How the platform sends email", "email smtp gmail microsoft outlook mail server sending password reset codes", "admin:branding_emailconfig_changelist"),
    ("E-mail log", "Every email sent or tried", "email log sent failed delivery history", "admin:notifications_emaillog_changelist"),
    ("Platform configuration", "Currency, trial days, sleep, backups, payments, sizing minimums", "platform configuration currency trial days sleep staging backup storage minimum", "admin:branding_platformconfig_changelist"),
    ("Free trial length", "How many days a trial lasts", "trial days free trial length", "admin:branding_platformconfig_changelist"),
    ("Staging sleep", "When idle staging environments are stopped", "sleep idle staging stop hours wake", "admin:branding_platformconfig_changelist"),
    ("Backup storage (S3, Google Drive)", "Where customer backups are kept", "backup storage s3 google drive bucket encryption key off server", "admin:branding_platformconfig_changelist"),
    ("Platform backups", "Backups of the platform's own database", "platform backup self backup database dump retention", "admin:branding_platformbackuprecord_changelist"),
    ("Extra backup storages (SFTP, S3, Google Drive)", "Any number of places that keep a copy of every backup", "backup storage sftp ssh copy second third offsite s3 drive target", "admin:infrastructure_backupstorage_changelist"),
    ("Own-source stacks", "Sell your own product as a stack", "own source stack product private repository custom white label addons", "admin:branding_sourcestack_changelist"),
    ("Unpaid projects, trial limits, reminders", "How long an unpaid or expired project is kept", "unpaid trial limit grace reminder suspend days remove", "admin:branding_platformconfig_changelist"),
    ("Visitor statistics", "Google Analytics, Tag Manager, Meta pixel, Search Console, Bing", "analytics google tag manager meta facebook pixel search console bing verification statistics", "admin:branding_brandconfig_changelist"),
    ("Server alerts, ticket auto-close", "When staff get an e-mail about a busy server", "server alert cpu memory disk busy percent ticket close automatic", "admin:branding_platformconfig_changelist"),
    ("Plans", "What customers can buy: sizes, staging, extras, trial, regions", "plans plan price size ram cpu storage staging featured trial region", "admin:billing_plan_changelist"),
    ("Pricing rules", "Price per CPU, RAM, storage, worker", "pricing rules price per cpu ram gb storage worker cost", "admin:billing_pricingrule_changelist"),
    ("Sizing minimums", "Smallest production and staging a plan may give", "sizing minimum staging production ram cpu rules percent", "admin:branding_platformconfig_changelist"),
    ("Subscriptions", "Each project's billing state", "subscriptions billing status past due suspended trial period", "admin:billing_subscription_changelist"),
    ("Invoices", "Invoices from the card provider", "invoices paid card stripe receipts", "admin:billing_invoice_changelist"),
    ("Invoices from us", "Invoices you write yourself", "custom invoice write invoice training setup reminder pdf", "admin:billing_custominvoice_changelist"),
    ("Bank transfer methods", "Your bank details", "bank transfer methods iban account details manual payment", "admin:billing_manualpaymentmethod_changelist"),
    ("Bank transfer payments", "Transfers customers report", "bank transfer payments approve reject receipt manual", "admin:billing_manualpayment_changelist"),
    ("Servers", "The machines apps run on", "servers machines nodes capacity ram disk docker host", "admin:infrastructure_server_changelist"),
    ("Create a cloud server", "Ask Linode, Hetzner or AWS for a machine", "cloud server create linode hetzner aws provision new machine", "admin:infrastructure_serverprovisionrequest_changelist"),
    ("Server snapshots", "Whole-machine images", "snapshot server image backup machine restore", "admin:infrastructure_serversnapshot_changelist"),
    ("Cloud provider accounts", "Which provider and which key", "cloud provider account token key linode hetzner aws credential", "admin:infrastructure_cloudprovideraccount_changelist"),
    ("Regions", "Where customers can run", "regions places location countries eu us price adjustment", "admin:infrastructure_deploymentregion_changelist"),
    ("DNS provider", "Cloudflare or Hostinger for project addresses", "dns cloudflare hostinger records addresses domain zone", "admin:infrastructure_dnsprovider_changelist"),
    ("Odoo Enterprise source", "Where Enterprise addons come from", "odoo enterprise source repository token addons edition", "admin:infrastructure_enterprisesource_changelist"),
    ("Integration credentials", "Encrypted tokens for storage and others", "integration credentials tokens secrets keys s3 drive", "admin:infrastructure_integrationcredential_changelist"),
    ("Stacks and versions", "Which stacks customers can pick", "stacks versions node django flask fastapi odoo dockerfile template repository", "admin:branding_stackconfig_changelist"),
    ("Database options", "PostgreSQL, MySQL, MongoDB and others", "database options postgres mysql mariadb mongodb valkey redis minio", "admin:branding_databaseoption_changelist"),
    ("GitHub installations", "Connected repositories", "github app installation repository connected", "admin:github_integration_githubinstallationlink_changelist"),
    ("Users", "Every account", "users accounts customers people impersonate staff password", "admin:accounts_user_changelist"),
    ("Workspaces", "One per customer account", "workspaces accounts owner customer", "admin:workspaces_workspace_changelist"),
    ("Projects", "Every project", "projects apps stack version edition backups open hide", "admin:projects_project_changelist"),
    ("Custom roles", "Named roles built on the built-in ones", "custom roles permissions contractor production access team", "admin:projects_customrole_changelist"),
    ("Project members and invitations", "Who is on which project", "members invitations team roles invite", "admin:projects_projectmember_changelist"),
    ("Environments and deployments", "Production, staging, development and their builds", "environments deployments builds failed logs staging production development", "admin:environments_environment_changelist"),
    ("Domains", "Free addresses and customer domains", "domains ssl certificate custom domain dns hostname", "admin:environments_domain_changelist"),
    ("Backups", "Customer backup records", "backups restore download customer data records", "admin:environments_backuprecord_changelist"),
    ("Backup access requests", "Customers asking for hidden backups", "backup access requests grants hide hidden customers ask", "admin:environments_backupaccessrequest_changelist"),
    ("Support tickets", "Customer help requests and ratings", "support tickets help reply rating close", "admin:support_ticket_changelist"),
    ("Contact messages", "Messages from the home page form", "contact messages form enquiries leads", "admin:branding_contactmessage_changelist"),
    ("Send a message to everyone", "Announcements to customers", "notifications broadcast announcement message send everyone bell", "admin:notifications_notification_changelist"),
    ("Audit events", "Who did what, when", "audit log events history security who", "admin:audit_auditevent_changelist"),
    ("Job heartbeats", "Whether scheduled jobs are running", "heartbeat scheduled jobs celery beat worker late stuck", "admin:core_jobheartbeat_changelist"),
]


def search(q: str) -> list[dict]:
    words = q.lower().split()
    rows = []
    for title, what, keywords, name in INDEX:
        hay = f"{title} {what} {keywords}".lower()
        score = sum(1 for w in words if w in hay) if words else 0
        if words and score == len(words):
            try:
                rows.append({"title": title, "what": what, "url": reverse(name), "score": score + (2 if words[0] in title.lower() else 0)})
            except NoReverseMatch:
                continue
    return sorted(rows, key=lambda r: -r["score"])


@staff_member_required
def find_view(request):
    from unfold.admin import ModelAdmin  # noqa: F401  (keeps the Unfold templates registered)

    q = request.GET.get("q", "").strip()
    return render(request, "admin/find_setting.html", {"q": q, "results": search(q) if q else [], "title": "Find a setting", **_admin_context(request)})


def _admin_context(request):
    from django.contrib import admin

    return admin.site.each_context(request)
