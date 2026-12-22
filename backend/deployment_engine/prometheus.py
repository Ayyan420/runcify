from datetime import datetime, timezone

import requests
from decouple import config

from deployment_engine.adapter import EnvironmentMetrics, MetricPoint, SlowRoute


import logging

logger = logging.getLogger(__name__)


class PrometheusUnavailable(RuntimeError):
    pass


class PrometheusClient:
    def __init__(self):
        self.base_url = config("PROMETHEUS_URL", default="").strip().rstrip("/")
        self.token = config("PROMETHEUS_TOKEN", default="").strip()
        self.timeout = config("PROMETHEUS_TIMEOUT_SECONDS", default=10, cast=int)

    def _require_config(self):
        if not self.base_url:
            raise PrometheusUnavailable("Prometheus is not configured. Set PROMETHEUS_URL.")

    def _headers(self):
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, path: str, params: dict):
        self._require_config()
        try:
            res = requests.get(
                f"{self.base_url}{path}",
                params=params,
                headers=self._headers(),
                timeout=self.timeout,
            )
            res.raise_for_status()
            payload = res.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Prometheus query failed: %s", exc)
            raise PrometheusUnavailable("Metrics are not available right now. The monitoring service did not answer; try again in a minute.") from exc
        if payload.get("status") != "success":
            logger.warning("Prometheus query failed: %s", payload.get("error") or payload)
            raise PrometheusUnavailable("Metrics are not available right now. The monitoring service gave an error; try again in a minute.")
        return payload.get("data", {})

    def _query(self, query: str) -> list:
        return self._request("/api/v1/query", {"query": query}).get("result", [])

    def _query_range(self, query: str, start: datetime, end: datetime, step: str) -> list:
        return self._request(
            "/api/v1/query_range",
            {
                "query": query,
                "start": start.timestamp(),
                "end": end.timestamp(),
                "step": step,
            },
        ).get("result", [])

    def _value(self, query: str, default=0.0) -> float:
        result = self._query(query)
        if not result:
            return default
        try:
            return float(result[0]["value"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            return default

    def _values(self, query: str, start: datetime, end: datetime, step: str) -> dict[int, float]:
        result = self._query_range(query, start, end, step)
        if not result:
            return {}
        values = {}
        for ts, raw in result[0].get("values", []):
            try:
                values[int(float(ts))] = float(raw)
            except (TypeError, ValueError):
                continue
        return values

    def _container_selector(self, environment) -> str:
        # cAdvisor converts Docker labels such as runcify.environment_id
        # into Prometheus labels like container_label_runcify_environment_id
        # -- true in general, but Coolify's "custom_labels" field (where
        # deployment_engine/coolify_engine.py sends these) is never
        # actually applied to the real running container (confirmed by
        # inspecting one: only Coolify's own labels, like "coolify.name",
        # are present). Prefer that reliably-applied label, keyed on the
        # Coolify application uuid stored as environment.container_ref,
        # over the runcify.* ones that only a hypothetical future
        # ssh_docker-style engine controlling `docker run` directly would
        # actually set. Only surfaced by wiring up a real Prometheus/
        # cAdvisor stack and finding it return no data for any real
        # Coolify-managed container.
        if environment.container_ref:
            return f'container_label_coolify_name="{environment.container_ref}"'
        return f'container_label_runcify_environment_id="{environment.id}",container_label_runcify_project_id="{environment.project_id}"'

    def _app_selector(self, environment) -> str:
        return f'runcify_environment_id="{environment.id}",runcify_project_id="{environment.project_id}"'

    def _ram_limit_mb(self, environment) -> int:
        plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
        if not plan:
            return 1024
        return plan.production_ram_mb if environment.kind == "production" else plan.staging_ram_mb

    def _disk_limit_gb(self, environment) -> int:
        plan = getattr(getattr(environment.project, "subscription", None), "plan", None)
        return plan.storage_gb if plan else 10

    def metrics(self, environment) -> EnvironmentMetrics:
        container = self._container_selector(environment)
        app = self._app_selector(environment)
        memory_limit = self._ram_limit_mb(environment)
        disk_limit = self._disk_limit_gb(environment)

        requests_per_second = self._value(
            f"sum(rate(http_requests_total{{{app}}}[5m]))",
            self._value(f"sum(rate(http_server_request_duration_seconds_count{{{app}}}[5m]))", 0),
        )
        latency_sum = self._value(f"sum(rate(http_request_duration_seconds_sum{{{app}}}[5m]))", 0)
        latency_count = self._value(f"sum(rate(http_request_duration_seconds_count{{{app}}}[5m]))", 0)
        if latency_count == 0:
            latency_sum = self._value(f"sum(rate(http_server_request_duration_seconds_sum{{{app}}}[5m]))", 0)
            latency_count = self._value(f"sum(rate(http_server_request_duration_seconds_count{{{app}}}[5m]))", 0)
        error_rate = self._value(f'sum(rate(http_requests_total{{{app},status=~"5.."}}[5m]))', 0)

        return EnvironmentMetrics(
            cpu_percent=round(self._value(f"sum(rate(container_cpu_usage_seconds_total{{{container}}}[5m])) * 100", 0), 1),
            ram_used_mb=int(self._value(f"sum(container_memory_working_set_bytes{{{container}}}) / 1024 / 1024", 0)),
            ram_limit_mb=memory_limit,
            disk_used_gb=round(self._value(f"sum(container_fs_usage_bytes{{{container}}}) / 1024 / 1024 / 1024", 0), 2),
            disk_limit_gb=disk_limit,
            requests_per_minute=round(requests_per_second * 60, 1),
            avg_response_ms=round((latency_sum / latency_count) * 1000, 0) if latency_count else 0,
            error_rate_percent=round((error_rate / requests_per_second) * 100, 2) if requests_per_second else 0,
            uptime_seconds=int(self._value(f"time() - max(container_start_time_seconds{{{container}}})", 0)),
            log_error_count_24h=0,
            log_warning_count_24h=0,
        )

    def history(self, environment, hours: int) -> list[MetricPoint]:
        now = datetime.now(timezone.utc)
        start = datetime.fromtimestamp(now.timestamp() - hours * 3600, tz=timezone.utc)
        step_seconds = max(60, int((hours * 3600) / 48))
        step = f"{step_seconds}s"
        container = self._container_selector(environment)
        app = self._app_selector(environment)

        cpu = self._values(f"sum(rate(container_cpu_usage_seconds_total{{{container}}}[5m])) * 100", start, now, step)
        requests = self._values(f"sum(rate(http_requests_total{{{app}}}[5m])) * 60", start, now, step)
        read = self._values(f"sum(rate(container_fs_reads_bytes_total{{{container}}}[5m])) / 1024", start, now, step)
        write = self._values(f"sum(rate(container_fs_writes_bytes_total{{{container}}}[5m])) / 1024", start, now, step)
        ram = self._values(f"sum(container_memory_working_set_bytes{{{container}}}) / 1024 / 1024", start, now, step)

        timestamps = sorted(set(cpu) | set(requests) | set(read) | set(write) | set(ram))
        return [
            MetricPoint(
                timestamp=datetime.fromtimestamp(ts, tz=timezone.utc),
                cpu_percent=round(cpu.get(ts, 0), 1),
                ram_used_mb=int(ram.get(ts, 0)),
                requests_per_minute=round(requests.get(ts, 0), 1),
                disk_read_kbps=round(read.get(ts, 0), 1),
                disk_write_kbps=round(write.get(ts, 0), 1),
            )
            for ts in timestamps
        ]

    def slow_routes(self, environment, hours: int) -> list[SlowRoute]:
        app = self._app_selector(environment)
        window = f"{max(5, min(hours * 60, 1440))}m"
        query = (
            "topk(10, "
            f"sum by (route) (rate(http_request_duration_seconds_sum{{{app}}}[{window}])) "
            "/ "
            f"sum by (route) (rate(http_request_duration_seconds_count{{{app}}}[{window}]))"
            ")"
        )
        rows = []
        for item in self._query(query):
            route = item.get("metric", {}).get("route") or item.get("metric", {}).get("path")
            if not route:
                continue
            avg_seconds = float(item.get("value", [0, 0])[1])
            count = self._value(f'sum(increase(http_request_duration_seconds_count{{{app},route="{route}"}}[{window}]))', 0)
            rows.append(SlowRoute(path=route, avg_ms=round(avg_seconds * 1000, 0), call_count=int(count)))
        return rows
