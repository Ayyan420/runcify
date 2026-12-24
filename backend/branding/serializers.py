from rest_framework import serializers

from branding.models import BrandConfig, ContactMessage, DatabaseOption, PlatformConfig, SocialLink, StackConfig, TeamMember


def _addresses():
    from django.conf import settings

    return (settings.SITE_URL or settings.FRONTEND_URL).rstrip("/"), settings.FRONTEND_URL.rstrip("/")


class BrandConfigSerializer(serializers.ModelSerializer):
    currency_code = serializers.SerializerMethodField()
    trial_days = serializers.SerializerMethodField()
    logo_url = serializers.SerializerMethodField()
    favicon_url = serializers.SerializerMethodField()
    seo_og_image_url = serializers.SerializerMethodField()
    social_links = serializers.SerializerMethodField()
    team_members = serializers.SerializerMethodField()
    faqs = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()
    comparison = serializers.SerializerMethodField()
    github_login_enabled = serializers.SerializerMethodField()
    site_url = serializers.SerializerMethodField()
    console_url = serializers.SerializerMethodField()

    def get_site_url(self, obj):
        return _addresses()[0]

    def get_console_url(self, obj):
        return _addresses()[1]

    def get_github_login_enabled(self, obj):
        from django.conf import settings

        return bool(settings.GITHUB_APP_CLIENT_ID and settings.GITHUB_APP_CLIENT_SECRET)

    page_seo = serializers.SerializerMethodField()
    help_articles = serializers.SerializerMethodField()

    def get_page_seo(self, obj):
        from branding.models import PageSeo

        return {p.path: {"title": p.title, "description": p.description, "hidden": p.hide_from_search} for p in PageSeo.objects.all()}

    def get_help_articles(self, obj):
        from branding.models import HelpArticle

        return [{"slug": a.slug, "title": a.title, "body": a.body} for a in HelpArticle.objects.filter(is_active=True)]

    def get_faqs(self, obj):
        from branding.models import FaqItem

        return [{"q": f.question, "a": f.answer} for f in FaqItem.objects.filter(is_active=True)]

    def get_features(self, obj):
        from branding.models import FeatureCard

        return [
            {"icon": f.icon, "title": f.title, "text": f.text, "wide": f.wide, "tags": [t.strip() for t in f.tags.split(",") if t.strip()]}
            for f in FeatureCard.objects.filter(is_active=True)
        ]

    def get_comparison(self, obj):
        from branding.models import ComparisonRow

        def cell(v):
            t = (v or "").strip()
            return True if t.lower() in ("yes", "true") else False if t.lower() in ("no", "false") else t

        rows = [
            {"feature": r.feature, "detail": r.detail, "ours": cell(r.ours), "others": [cell(r.other_1), cell(r.other_2), cell(r.other_3)]}
            for r in ComparisonRow.objects.filter(is_active=True)
        ]
        names = [n.strip() for n in (obj.comparison_names or "").split(",") if n.strip()][:3]
        return {"names": names, "rows": rows} if rows and names else {"names": [], "rows": []}

    class Meta:
        model = BrandConfig
        fields = [
            "product_name",
            "hero_title",
            "hero_subtitle",
            "faqs",
            "page_seo",
            "help_articles",
            "features",
            "comparison",
            "github_login_enabled",
            "site_url",
            "console_url",
            "logo_url",
            "favicon_url",
            "primary_color",
            "support_email",
            "default_environment_domain",
            "google_oauth_enabled",
            "google_oauth_client_id",
            "currency_code",
            "trial_days",
            "seo_title",
            "seo_description",
            "seo_keywords",
            "google_analytics_id",
            "google_tag_manager_id",
            "meta_pixel_id",
            "seo_og_image_url",
            "social_links",
            "footer_links",
            "footer_tagline",
            "copyright_name",
            "seo_twitter_handle",
            "team_kicker",
            "team_title",
            "team_intro",
            "contact_kicker",
            "contact_title",
            "contact_intro",
            "contact_response_text",
            "contact_enterprise_title",
            "contact_enterprise_text",
            "team_members",
            "terms_of_service",
            "privacy_policy",
        ]

    def get_currency_code(self, obj):
        platform = PlatformConfig.objects.first()
        return getattr(platform, "currency_code", "USD")

    def get_trial_days(self, obj):
        from projects.serializers import trial_days

        return trial_days()

    def _absolute(self, request, url):
        if not url:
            return ""
        return request.build_absolute_uri(url) if request else url

    def get_logo_url(self, obj):
        request = self.context.get("request")
        if obj.logo:
            return self._absolute(request, obj.logo.url)
        return obj.logo_url

    def get_favicon_url(self, obj):
        request = self.context.get("request")
        if obj.favicon:
            return self._absolute(request, obj.favicon.url)
        return obj.favicon_url

    def get_seo_og_image_url(self, obj):
        request = self.context.get("request")
        return self._absolute(request, obj.seo_og_image.url) if obj.seo_og_image else ""

    footer_links = serializers.SerializerMethodField()

    def get_footer_links(self, obj):
        from branding.models import FooterLink

        return [{"group": f.group, "label": f.label, "url": f.url, "new_tab": f.new_tab} for f in FooterLink.objects.filter(is_active=True)]

    def get_social_links(self, obj):
        return SocialLinkSerializer(SocialLink.objects.filter(is_active=True), many=True).data

    def get_team_members(self, obj):
        request = self.context.get("request")
        return TeamMemberSerializer(
            TeamMember.objects.filter(is_active=True), many=True, context={"request": request}
        ).data


class SocialLinkSerializer(serializers.ModelSerializer):
    label = serializers.SerializerMethodField()

    class Meta:
        model = SocialLink
        fields = ["platform", "label", "url"]

    def get_label(self, obj):
        return obj.label or obj.get_platform_display()


class TeamMemberSerializer(serializers.ModelSerializer):
    photo_url = serializers.SerializerMethodField()

    class Meta:
        model = TeamMember
        fields = ["name", "role_title", "bio", "linkedin_url", "github_url", "portfolio_url", "photo_url"]

    def get_photo_url(self, obj):
        request = self.context.get("request")
        if not obj.photo:
            return ""
        return request.build_absolute_uri(obj.photo.url) if request else obj.photo.url


class StackConfigSerializer(serializers.ModelSerializer):
    logo_url = serializers.SerializerMethodField()
    regions = serializers.SlugRelatedField(slug_field="code", many=True, read_only=True)

    def get_logo_url(self, obj):
        request = self.context.get("request")
        return "" if not obj.logo else request.build_absolute_uri(obj.logo.url) if request else obj.logo.url

    class Meta:
        model = StackConfig
        fields = ["logo_url", "staff_only", "regions", "stack", "label", "subtitle", "versions", "allowed_database_keys", "default_database_key", "is_active"]


class DatabaseOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = DatabaseOption
        fields = ["key", "label", "description", "supported_stacks", "is_active"]


class ContactMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactMessage
        fields = ["name", "email", "message"]

    def validate_name(self, value):
        return value.strip()

    def validate_message(self, value):
        value = value.strip()
        if len(value) < 10:
            raise serializers.ValidationError("Message must be at least 10 characters.")
        return value
