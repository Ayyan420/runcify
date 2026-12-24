import re

from rest_framework import serializers

from environments.models import BackupRecord, Deployment, Domain, Environment
from environments.models import Secret


class DomainSerializer(serializers.ModelSerializer):
    class Meta:
        model = Domain
        fields = ["id", "hostname", "kind", "ssl_status", "ssl_source", "custom_ssl_uploaded_at", "ssl_expires_at", "dns_ok", "dns_checked_at", "dns_message", "created_at"]
        read_only_fields = fields


_HOSTNAME_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$")


class CustomDomainCreateSerializer(serializers.Serializer):
    """docs/dev/15-custom-domains.md: POST /environments/{id}/domains/."""

    hostname = serializers.CharField(max_length=255)

    def validate_hostname(self, value):
        value = value.lower().strip()
        if not _HOSTNAME_RE.match(value):
            raise serializers.ValidationError("Not a valid hostname.")
        if is_platform_host(value):
            raise serializers.ValidationError("This name belongs to the platform. Use a domain of your own.")
        if Domain.objects.filter(hostname=value).exists():
            raise serializers.ValidationError("This domain is already in use.")
        return value


def is_platform_host(name: str) -> bool:
    """The console, the API and the free addresses. If a customer could claim one, the proxy might send the platform's own visitors to their app."""
    from urllib.parse import urlparse

    from django.conf import settings

    from branding.domains import default_environment_domain

    base = default_environment_domain().lower()
    own = {(urlparse(settings.FRONTEND_URL).hostname or "").lower(), *(h.lower().lstrip(".") for h in settings.ALLOWED_HOSTS if h != "*")}
    return name in own or (bool(base) and (name == base or name.endswith("." + base)))


class CustomSSLUploadSerializer(serializers.Serializer):
    """docs/dev/15-custom-domains.md: POST .../domains/{id}/ssl/ -- bring
    your own certificate instead of the automatic Let's Encrypt one."""

    certificate_pem = serializers.CharField()
    private_key_pem = serializers.CharField()

    def validate_certificate_pem(self, value):
        value = value.strip()
        if "BEGIN CERTIFICATE" not in value:
            raise serializers.ValidationError("This does not look like a PEM certificate.")
        return value

    def validate_private_key_pem(self, value):
        value = value.strip()
        if "PRIVATE KEY" not in value:
            raise serializers.ValidationError("This does not look like a PEM private key.")
        return value


class RestoreOTPRequestSerializer(serializers.Serializer):
    target_environment_id = serializers.UUIDField()


class RestoreOTPConfirmSerializer(serializers.Serializer):
    target_environment_id = serializers.UUIDField()
    code = serializers.CharField(max_length=6)


class BackupImportOTPRequestSerializer(serializers.Serializer):
    import_token = serializers.CharField(max_length=128)
    target_environment_id = serializers.UUIDField()


class BackupImportExecuteSerializer(serializers.Serializer):
    import_token = serializers.CharField(max_length=128)
    target_environment_id = serializers.UUIDField()
    code = serializers.CharField(max_length=6, required=False, allow_blank=True, default="")


class EnvironmentSerializer(serializers.ModelSerializer):
    domains = DomainSerializer(many=True, read_only=True)
    # docs/dev/08-security-model.md: customers see the region their
    # environment runs in, not the specific Server (name/provider/cost are
    # operator-internal -- visible in the Ops Panel, not this API).
    region = serializers.CharField(source="server.region", read_only=True, default=None)
    latest_commit = serializers.SerializerMethodField()

    class Meta:
        model = Environment
        fields = ["id", "kind", "branch", "status", "keep_awake", "allow_outgoing_mail", "maintenance_mode", "domains", "region", "latest_commit", "created_at"]
        read_only_fields = fields

    def get_latest_commit(self, obj):
        deployment = obj.deployments.filter(status__in=["queued", "building", "testing", "deploying", "succeeded", "rolled_back"]).first()
        if not deployment:
            return None
        return {
            "sha": deployment.git_commit_sha,
            "message": deployment.commit_message,
            "author": deployment.commit_author,
            "url": deployment.commit_url,
            "status": deployment.status,
            "created_at": deployment.created_at,
        }


class DeploymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Deployment
        fields = [
            "id", "git_commit_sha", "image_ref", "status", "triggered_by", "odoo_modules",
            "commit_message", "commit_author", "commit_url", "started_at", "finished_at", "created_at",
        ]
        read_only_fields = fields


class BackupRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = BackupRecord
        fields = ["id", "kind", "size_bytes", "verified_restored_at", "created_at"]
        read_only_fields = fields


class SecretSerializer(serializers.ModelSerializer):
    value = serializers.CharField(write_only=True, max_length=2000, required=False, allow_blank=True)

    class Meta:
        model = Secret
        fields = ["id", "key", "value", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_key(self, value):
        value = value.strip().upper()
        if not re.match(r"^[A-Z_][A-Z0-9_]*$", value):
            raise serializers.ValidationError("Use an environment variable name like DATABASE_URL or API_TOKEN.")
        return value


class EnvironmentMetricsSerializer(serializers.Serializer):
    cpu_percent = serializers.FloatField()
    ram_used_mb = serializers.IntegerField()
    ram_limit_mb = serializers.IntegerField()
    disk_used_gb = serializers.FloatField()
    disk_limit_gb = serializers.IntegerField()
    requests_per_minute = serializers.FloatField()
    avg_response_ms = serializers.FloatField()
    error_rate_percent = serializers.FloatField()
    uptime_seconds = serializers.IntegerField()
    log_error_count_24h = serializers.IntegerField()
    log_warning_count_24h = serializers.IntegerField()


class MetricPointSerializer(serializers.Serializer):
    timestamp = serializers.DateTimeField()
    cpu_percent = serializers.FloatField()
    ram_used_mb = serializers.IntegerField()
    requests_per_minute = serializers.FloatField()
    disk_read_kbps = serializers.FloatField()
    disk_write_kbps = serializers.FloatField()


class SlowRouteSerializer(serializers.Serializer):
    path = serializers.CharField()
    avg_ms = serializers.FloatField()
    call_count = serializers.IntegerField()


class DevelopmentEnvironmentCreateSerializer(serializers.Serializer):
    """docs/dev/18-development-environments.md: POST /projects/{id}/environments/development/."""

    branch = serializers.CharField(max_length=255)
    source_branch = serializers.CharField(max_length=255)

    def validate_branch(self, value):
        value = value.strip()
        if not re.match(r"^[A-Za-z0-9._/-]+$", value):
            raise serializers.ValidationError("Branch names may contain letters, numbers, dots, dashes, underscores, and slashes.")
        if value.startswith("/") or value.endswith("/") or "//" in value:
            raise serializers.ValidationError("Enter a valid Git branch name.")
        return value

    def validate_source_branch(self, value):
        return value.strip()


class StagingEnvironmentCreateSerializer(serializers.Serializer):
    """POST /projects/{id}/environments/staging/ -- add a staging
    environment beyond the plan's included count, billed the same way
    extra staging picked at project-creation time is (see
    projects/serializers.py's ProjectCreateSerializer)."""

    branch = serializers.CharField(max_length=255)

    def validate_branch(self, value):
        value = value.strip()
        if not re.match(r"^[A-Za-z0-9._/-]+$", value):
            raise serializers.ValidationError("Names may contain letters, numbers, dots, dashes, underscores, and slashes.")
        if value.startswith("/") or value.endswith("/") or "//" in value:
            raise serializers.ValidationError("Enter a valid name.")
        return value
