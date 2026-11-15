import time
from prometheus_client import Counter, Histogram

REQUESTS = Counter(
    "app_http_requests_total", "HTTP responses", ["method", "route", "status"]
)
LATENCY = Histogram("app_http_seconds", "HTTP latency", ["method", "route"])


class MetricsMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        route = (
            getattr(getattr(request, "resolver_match", None), "route", "unmatched")
            or "unmatched"
        )
        REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        LATENCY.labels(request.method, route).observe(time.perf_counter() - start)
        return response
