from time import perf_counter

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from observability.metrics import HTTP_DURATION, HTTP_REQUESTS, IN_FLIGHT
from observability.tracing import bind_trace

EXCLUDED = {"/metrics", "/health/live", "/health/ready"}


class MetricsMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in EXCLUDED:
            await self.app(scope, receive, send)
            return

        started = perf_counter()
        status = 500
        finished = False
        IN_FLIGHT.inc()

        def record() -> None:
            # После маршрутизации FastAPI сохраняет шаблон в scope.
            path = getattr(scope.get("route"), "path", "unmatched")
            method = scope["method"]
            if method not in {
                "GET",
                "POST",
                "PUT",
                "PATCH",
                "DELETE",
                "HEAD",
                "OPTIONS",
                "TRACE",
                "CONNECT",
            }:
                method = "OTHER"
            IN_FLIGHT.dec()
            HTTP_REQUESTS.labels(method, path, str(status)).inc()
            HTTP_DURATION.labels(method, path).observe(perf_counter() - started)

        async def send_response(message: Message) -> None:
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            # Фоновая запись аудита происходит после отправки ответа.
            if message["type"] == "http.response.body" and not message.get("more_body"):
                finished = True
                record()

        try:
            await self.app(scope, receive, send_response)
        finally:
            if not finished:
                status = 500
                record()


class TraceMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        with bind_trace(Headers(scope=scope).get("x-request-id")) as current:
            scope.setdefault("state", {})["trace_id"] = current

            async def send_response(message: Message) -> None:
                if message["type"] == "http.response.start":
                    MutableHeaders(scope=message)["X-Request-ID"] = current
                await send(message)

            await self.app(scope, receive, send_response)
