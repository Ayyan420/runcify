"""POST /environments/<id>/sleep/ and /wake/ -- stop or start a staging/development environment by hand."""

from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import record
from deployment_engine.adapter import get_engine
from environments.models import Environment
from environments.views import _can_operate, _deny, _subscription_locked, _subscription_locked_response


class _Base(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def load(self, request, environment_id):
        env = get_object_or_404(Environment.objects.for_user(request.user).select_related("project__workspace"), pk=environment_id)
        if not _can_operate(request.user, env):
            return env, _deny("You cannot change this environment.")
        if _subscription_locked(env.project):
            return env, _subscription_locked_response()
        return env, None


class EnvironmentSleepView(_Base):
    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.kind == "production":
            return Response({"error": {"code": "production_never_sleeps", "message": "Production cannot be put to sleep."}}, status=409)
        if env.status != "running":
            return Response({"error": {"code": "not_running", "message": f"This environment is {env.status}."}}, status=409)
        get_engine().stop(env)
        Environment.objects.filter(pk=env.pk).update(status="sleeping")
        record("environment.slept", env, actor=request.user, reason="manual")
        return Response({"status": "sleeping"})


class EnvironmentWakeView(_Base):
    def post(self, request, environment_id):
        env, denied = self.load(request, environment_id)
        if denied:
            return denied
        if env.status != "sleeping":
            return Response({"error": {"code": "not_sleeping", "message": f"This environment is {env.status}, not asleep."}}, status=409)
        from environments.waker import wake

        wake(env, actor=request.user)
        return Response({"status": "running"})


class EnvironmentBuildLogView(_Base):
    """GET /environments/<id>/build-log/?offset=N -- lines of the current or latest deploy since `offset`."""

    def get(self, request, environment_id):
        from environments import buildlog

        env = get_object_or_404(Environment.objects.for_user(request.user), pk=environment_id)
        try:
            offset = int(request.query_params.get("offset", 0))
        except ValueError:
            offset = 0
        return Response(buildlog.read(env.id, offset))
