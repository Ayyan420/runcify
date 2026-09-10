from datetime import datetime

import requests
from decouple import config

from deployment_engine.adapter import LogLine


class LokiUnavailable(RuntimeError):
    pass


class LokiClient:
    def __init__(self):
        self.base_url = config("LOKI_URL", default="").strip().rstrip("/")
        self.token = config("LOKI_TOKEN", default="").strip()
        self.timeout = config("LOKI_TIMEOUT_SECONDS", default=10, cast=int)

    def _require_config(self):
        if not self.base_url:
            raise LokiUnavailable("Loki is not configured. Set LOKI_URL.")

    def _headers(self):
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _selector(self, environment) -> str:
        return (
            "{"
            f'runcify_environment_id="{environment.id}",'
            f'runcify_project_id="{environment.project_id}"'
            "}"
        )

    def query_range(self, environment, since: datetime | None = None) -> list[LogLine]:
        self._require_config()
        params = {"query": self._selector(environment), "limit": 500, "direction": "backward"}
        if since:
            params["start"] = str(int(since.timestamp() * 1_000_000_000))
        try:
            res = requests.get(
                f"{self.base_url}/loki/api/v1/query_range",
                params=params,
                headers=self._headers(),
                timeout=self.timeout,
            )
            res.raise_for_status()
            payload = res.json()
        except (requests.RequestException, ValueError) as exc:
            raise LokiUnavailable(f"Loki query failed: {exc}") from exc
        if payload.get("status") != "success":
            raise LokiUnavailable(f"Loki query failed: {payload.get('error') or payload}")

        lines = []
        for stream in payload.get("data", {}).get("result", []):
            for raw_ns, text in stream.get("values", []):
                try:
                    timestamp = datetime.fromtimestamp(int(raw_ns) / 1_000_000_000)
                except (TypeError, ValueError):
                    timestamp = since or datetime.utcnow()
                lower = text.lower()
                level = "error" if "error" in lower else "warning" if "warn" in lower else "info"
                lines.append(LogLine(timestamp=timestamp, text=text, level=level))
        return lines
