"""GET /environments/<id>/uptime/ and the alert-rule endpoints."""

from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from environments.models import AlertRule, Environment
from environments.monitoring import summary
from environments.views import _can_operate, _deny

RANGES = {"1h": 1, "24h": 24, "7d": 168, "14d": 336}


def _env(request, environment_id):
    return get_object_or_404(Environment.objects.for_user(request.user).select_related("project"), pk=environment_id)


class UptimeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = _env(request, environment_id)
        return Response(summary(env, RANGES.get(request.query_params.get("range", "24h"), 24)))


class AlertRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertRule
        fields = ["id", "metric", "threshold", "enabled", "firing", "last_fired_at"]
        read_only_fields = ["id", "firing", "last_fired_at"]

    def validate(self, data):
        metric = data.get("metric") or getattr(self.instance, "metric", None)
        threshold = data.get("threshold", getattr(self.instance, "threshold", None))
        if metric in ("cpu", "memory") and not (1 <= threshold <= 100):
            raise serializers.ValidationError({"threshold": "Use a percent between 1 and 100."})
        if metric == "down" and not (1 <= threshold <= 20):
            raise serializers.ValidationError({"threshold": "Use between 1 and 20 failed checks."})
        return data


class AlertRuleListView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, environment_id):
        env = _env(request, environment_id)
        return Response(AlertRuleSerializer(env.alert_rules.all(), many=True).data)

    def post(self, request, environment_id):
        """Creates or updates the rule for a metric (one rule per metric per environment)."""
        env = _env(request, environment_id)
        if not _can_operate(request.user, env):
            return _deny("Only owners, admins and developers can change alerts.")
        instance = env.alert_rules.filter(metric=request.data.get("metric")).first()
        ser = AlertRuleSerializer(instance, data=request.data, partial=bool(instance))
        ser.is_valid(raise_exception=True)
        rule = ser.save(environment=env)
        record("alert_rule.saved", env, actor=request.user, metric=rule.metric, threshold=rule.threshold)
        return Response(AlertRuleSerializer(rule).data, status=200 if instance else 201)


class AlertRuleDeleteView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def delete(self, request, environment_id, rule_id):
        env = _env(request, environment_id)
        if not _can_operate(request.user, env):
            return _deny("Only owners, admins and developers can change alerts.")
        get_object_or_404(AlertRule, pk=rule_id, environment=env).delete()
        return Response(status=204)
