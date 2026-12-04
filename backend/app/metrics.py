"""Métriques Prometheus de l'API (requêtes, latence, erreurs)."""
from __future__ import annotations

import time

from fastapi import Request
from prometheus_client import Counter, Histogram

REQUESTS = Counter("http_requests_total", "Requêtes HTTP", ["method", "path", "status"])
LATENCY = Histogram("http_request_duration_seconds", "Latence des requêtes HTTP",
                    ["method", "path"])


async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", "unmatched")  # évite l'explosion des labels
    LATENCY.labels(request.method, path).observe(time.perf_counter() - start)
    REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    return response
