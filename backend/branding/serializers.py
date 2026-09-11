from rest_framework import serializers

from branding.models import BrandConfig, ContactMessage, DatabaseOption, PlatformConfig, SocialLink, StackConfig, TeamMember


class BrandConfigSerializer(serializers.ModelSerializer):
    currency_code = serializers.SerializerMethodField()
    trial_days = serializers.SerializerMethodField()
    logo_url = serializers.SerializerMethodField()
    favicon_url = serializers.SerializerMethodField()
    seo_og_image_url = serializers.SerializerMethodField()
    social_links = serializers.SerializerMethodField()
    team_members = serializers.SerializerMethodField()

    class Meta:
        model = BrandConfig
        fields = [
            "product_name",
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
            "seo_og_image_url",
            "social_links",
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
    class Meta:
        model = StackConfig
        fields = ["stack", "label", "subtitle", "versions", "allowed_database_keys", "default_database_key", "is_active"]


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
