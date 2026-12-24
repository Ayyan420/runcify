from django.contrib import admin
from django.utils.html import format_html

from branding.models import (FooterLink, 
    FaqItem,
    HelpArticle,
    PageSeo,
    FeatureCard,
    BrandConfig,
    ComparisonRow,
    ContactMessage,
    DatabaseOption,
    EmailConfig,
    PlatformBackupRecord,
    PlatformConfig,
    SocialLink,
    SourceStack,
    StackConfig,
    TeamMember,
)


@admin.register(FaqItem)
class FaqItemAdmin(admin.ModelAdmin):
    list_display = ["question", "sort_order", "is_active"]
    list_editable = ["sort_order", "is_active"]


@admin.register(FeatureCard)
class FeatureCardAdmin(admin.ModelAdmin):
    list_display = ["title", "icon", "wide", "sort_order", "is_active"]
    list_editable = ["sort_order", "is_active"]


@admin.register(ComparisonRow)
class ComparisonRowAdmin(admin.ModelAdmin):
    list_display = ["feature", "ours", "other_1", "other_2", "other_3", "sort_order", "is_active"]
    list_editable = ["sort_order", "is_active"]


@admin.register(BrandConfig)
class BrandConfigAdmin(admin.ModelAdmin):
    fieldsets = [
        ("Home page", {"fields": ["hero_title", "hero_subtitle", "comparison_names"], "description": "Leave blank to use the built-in text. Feature cards and questions are edited under Feature cards and FAQ items."}),
        ("Branding", {"fields": ["product_name", "logo", "logo_url", "favicon", "favicon_url", "primary_color", "support_email", "default_environment_domain"]}),
        ("SEO and link previews", {"fields": ["seo_title", "seo_description", "seo_keywords", "seo_og_image", "seo_twitter_handle"], "description": "Title up to 70 characters, description up to 160 is best. The share image (1200x630) is used for link previews. Sitemap, robots.txt and the page address are generated for you."}),
        ("Visitor statistics and site ownership", {"fields": ["google_analytics_id", "google_tag_manager_id", "meta_pixel_id", "google_site_verification", "bing_site_verification"], "description": "Loaded on the public pages only, never in the console. In many countries you must ask visitors first: a small question appears by itself when one of the first three is filled in."}),
        ("Team section", {"fields": ["team_kicker", "team_title", "team_intro"], "description": "The text above the team cards on the home page. The people themselves are under Team members. Blank uses the built-in text."}),
        ("Contact section", {"fields": ["contact_kicker", "contact_title", "contact_intro", "contact_response_text", "contact_enterprise_title", "contact_enterprise_text"], "description": "The text of the contact block on the home page. The support email is under Branding; messages sent from the form are under Contact messages."}),
        ("Footer", {"fields": ["footer_tagline", "copyright_name"], "description": "Footer columns are edited under Footer links; social icons under Social links."}),
        ("Login providers", {"fields": ["google_oauth_enabled", "google_oauth_client_id"]}),
        ("Legal", {"fields": ["terms_of_service", "privacy_policy"], "description": "Plain text, rendered as paragraphs on /terms and /privacy. Have counsel review before relying on this for a real launch."}),
    ]

    def has_add_permission(self, request):
        # Single-row table -- docs/dev/11-branding-and-white-label.md.
        return not BrandConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(FooterLink)
class FooterLinkAdmin(admin.ModelAdmin):
    list_display = ["group", "label", "url", "new_tab", "is_active", "sort_order"]
    list_filter = ["group", "is_active", "new_tab"]
    search_fields = ["group", "label", "url"]
    list_editable = ["sort_order", "is_active"]


@admin.register(SocialLink)
class SocialLinkAdmin(admin.ModelAdmin):
    list_display = ["platform", "label", "url", "is_active", "sort_order"]
    list_filter = ["platform", "is_active"]
    search_fields = ["label", "url"]


@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ["photo_thumbnail", "name", "role_title", "is_active", "sort_order"]
    list_filter = ["is_active"]
    search_fields = ["name", "role_title"]
    fieldsets = [
        (None, {"fields": ["name", "role_title", "photo", "bio"]}),
        ("Links", {"fields": ["linkedin_url", "github_url", "portfolio_url"]}),
        ("Display", {"fields": ["is_active", "sort_order"]}),
    ]

    @admin.display(description="Photo")
    def photo_thumbnail(self, obj):
        if not obj.photo:
            return "—"
        return format_html('<img src="{}" style="height:32px;width:32px;border-radius:50%;object-fit:cover;">', obj.photo.url)


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "notified", "handled_at", "created_at"]
    list_filter = ["notified", "handled_at"]
    search_fields = ["name", "email", "message"]
    readonly_fields = ["name", "email", "message", "notified", "created_at"]

    def has_add_permission(self, request):
        return False


@admin.register(StackConfig)
class StackConfigAdmin(admin.ModelAdmin):
    list_display = ["label", "stack", "default_database_key", "allowed_database_keys", "is_active", "sort_order"]
    list_filter = ["is_active", "stack"]
    search_fields = ["label", "subtitle"]
    fieldsets = [
        (None, {"fields": ["stack", "label", "subtitle", "logo", "versions", "is_active", "staff_only", "regions", "sort_order"]}),
        ("Database availability", {"fields": ["default_database_key", "allowed_database_keys"]}),
        ("Starter template", {"fields": ["template_repo"]}),
    ]


@admin.register(SourceStack)
class SourceStackAdmin(admin.ModelAdmin):
    list_display = ["label", "key", "repo_full_name", "staff_only", "is_active", "sort_order"]
    list_filter = ["is_active", "staff_only"]
    search_fields = ["label", "key", "repo_full_name"]
    fieldsets = [
        (None, {"fields": ["key", "label", "subtitle", "logo", "is_active", "staff_only", "sort_order"]}),
        ("Your source code", {"fields": ["repo_full_name", "token", "versions", "dockerfile_path"], "description": "Your product is built from this repository, once per version. Customers never see the repository or the token."}),
        ("How it runs", {"fields": ["addons_path", "app_port", "health_check_path", "database"], "description": "The customer's own repository is copied into the addons folder."}),
    ]

    def get_readonly_fields(self, request, obj=None):
        return ["key"] if obj else []

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        field = super().formfield_for_dbfield(db_field, request, **kwargs)
        if db_field.name == "token":
            from django import forms

            field.widget = forms.PasswordInput(render_value=False)
            field.help_text += " Leave it empty to keep the one that is saved."
        return field

    def save_model(self, request, obj, form, change):
        if change and not form.cleaned_data.get("token"):
            obj.token = SourceStack.objects.get(pk=obj.pk).token
        super().save_model(request, obj, form, change)


@admin.register(DatabaseOption)
class DatabaseOptionAdmin(admin.ModelAdmin):
    list_display = ["label", "key", "is_active", "sort_order"]
    list_filter = ["is_active", "key"]
    search_fields = ["label", "description"]


@admin.register(PlatformConfig)
class PlatformConfigAdmin(admin.ModelAdmin):
    fieldsets = [
        ("Deployment", {"fields": ["deployment_mode"]}),
        ("Payments", {"fields": ["payment_provider", "payment_public_label", "currency_code"]}),
        ("Trials and unpaid projects", {"fields": ["require_verified_email", "trial_days", "max_trial_projects", "reminder_days", "trial_grace_days", "suspend_after_days", "unpaid_start_days"]}),
        ("Dedicated servers", {"fields": ["auto_buy_dedicated_servers", "max_auto_servers", "dedicated_checklist"]}),
        ("Support and alerts", {"fields": ["ticket_autoclose_days", "server_alert_percent"]}),
        ("Backups", {"fields": ["backups_enabled", "main_backup_storage", "backup_target", "backup_local_directory", "backup_copy_target", "backup_copy_local_directory", "backup_times_utc", "customer_downloads_enabled", "staging_restore_enabled", "max_import_gb", "deleted_backup_days"]}),
        (
            "Runcify's own database backup",
            {
                "fields": ["self_backup_enabled", "self_backup_retention_count"],
                "description": (
                    "This backs up Runcify's OWN database (every account, project, subscription, "
                    "billing record) -- not customer environments, which is what the 'Backups' "
                    "section above controls. Runs daily via celery-beat (branding.tasks."
                    "run_platform_backup) to the same backup_target selected above. See PlatformBackupRecord below for the list."
                ),
            },
        ),
        ("Development environments", {"fields": ["development_database_mode"]}),
        (
            "Sleeping idle environments",
            {
                "fields": ["staging_sleep_hours"],
                "description": "Staging and development environments with no network traffic for this many hours are stopped to save resources (data is kept; Wake or a deploy starts them). Production never sleeps. 0 turns it off.",
            },
        ),
        (
            "Sizing rules",
            {
                "fields": ["min_staging_ram_mb", "min_staging_cpu", "min_production_ram_mb", "min_production_cpu"],
                "description": "The smallest staging and production a plan may give. A plan under these is refused when you save it (Plans).",
            },
        ),
        (
            "Shared-server capacity",
            {
                "fields": ["min_free_disk_percent", "manual_backup_retention_days", "safety_backup_retention_days", "delete_expired_backups"],
                "description": (
                    "How much of every shared server's disk must always stay free. Blocks new projects, "
                    "staging/dev environments, storage add-ons, and plan upgrades once a server would drop "
                    "below this -- and warns a project's owner once their own usage gets this close to their "
                    "plan's storage quota. Checked hourly (infrastructure.tasks.check_storage_capacity) and "
                    "at the moment of any capacity-consuming action."
                ),
            },
        ),
    ]

    readonly_fields = ["dedicated_checklist"]

    @admin.display(description="Is it ready?")
    def dedicated_checklist(self, obj):
        from django.utils.html import format_html_join

        from infrastructure import dedicated

        return format_html_join("", "<div>{}</div>", ((line,) for line in dedicated.checklist()))

    def has_add_permission(self, request):
        return not PlatformConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PlatformBackupRecord)
class PlatformBackupRecordAdmin(admin.ModelAdmin):
    # Append-only, same reasoning as environments.admin.DeploymentAdmin --
    # these come from a real pg_dump run, not something to hand-edit.
    list_display = ["created_at", "size_bytes", "checksum"]
    readonly_fields = [f.name for f in PlatformBackupRecord._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(EmailConfig)
class EmailConfigAdmin(admin.ModelAdmin):
    fieldsets = [
        ("Status", {"fields": ["enabled", "provider"]}),
        ("Sender", {"fields": ["from_name", "from_email", "reply_to_email"]}),
        ("SMTP server (custom_smtp / gmail / outlook / ses / azure)", {"fields": ["host", "port", "security", "username", "password", "timeout_seconds"]}),
        (
            "OAuth app (gmail_oauth / microsoft_oauth)",
            {
                "fields": ["oauth_client_id", "oauth_client_secret", "oauth_refresh_token", "oauth_tenant_id"],
                "description": (
                    "gmail_oauth: create an OAuth client in Google Cloud Console with the "
                    "gmail.send scope, then obtain a refresh token once via its consent screen. "
                    "microsoft_oauth: register an app in Azure Portal with Mail.Send permission "
                    "and do the same. Only the refresh token is stored long-term; each send "
                    "exchanges it for a short-lived access token."
                ),
            },
        ),
    ]

    def has_add_permission(self, request):
        return not EmailConfig.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(HelpArticle)
class HelpArticleAdmin(admin.ModelAdmin):
    list_display = ["title", "slug", "sort_order", "is_active"]
    list_editable = ["sort_order", "is_active"]
    search_fields = ["title", "body"]
    prepopulated_fields = {"slug": ["title"]}


@admin.register(PageSeo)
class PageSeoAdmin(admin.ModelAdmin):
    list_display = ["path", "title", "description", "hide_from_search"]
