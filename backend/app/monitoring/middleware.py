import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from .prometheus import HTTP_LATENCY, HTTP_REQUESTS
from .store import RequestEvent


class MetricsMiddleware(BaseHTTPMiddleware):
    """Times every request. Route *templates* (/api/models/{name}) are used as labels to keep cardinality bounded."""

    async def dispatch(self, request: Request, call_next):
        t0 = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            ms = (time.perf_counter() - t0) * 1000
            route_obj = request.scope.get("route")
            route = getattr(route_obj, "path", None) or "unmatched"
            ctx = getattr(request.state, "metrics_ctx", {})
            request.app.state.metrics.record_request(RequestEvent(
                ts=time.time(), route=route, method=request.method, status=status, latency_ms=ms,
                model_ms=ctx.get("model_ms"), model=ctx.get("model")))
            HTTP_REQUESTS.labels(request.method, route, str(status)).inc()
            HTTP_LATENCY.labels(route).observe(ms / 1000)
