import os
import time
import uuid
from collections import defaultdict, deque
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("x-request-id", "").strip() or str(uuid.uuid4())
        started = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if os.getenv("CODEGUARD_ENV", "development").lower() == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        print(
            f"{request_id} {request.method} {request.url.path} "
            f"{response.status_code} {duration_ms}ms",
            flush=True,
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.events: dict[str, deque] = defaultdict(deque)
        self.general_limit = int(os.getenv("CODEGUARD_RATE_LIMIT", "120"))
        self.auth_limit = int(os.getenv("CODEGUARD_AUTH_RATE_LIMIT", "1000"))

    async def dispatch(self, request: Request, call_next):
        key = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        key = key or (request.client.host if request.client else "unknown")
        now = time.monotonic()
        window = 60
        bucket = f"{key}:{'auth' if request.url.path.startswith('/api/auth/') else 'general'}"
        limit = self.auth_limit if bucket.endswith(":auth") else self.general_limit
        events = self.events[bucket]
        while events and now - events[0] >= window:
            events.popleft()
        if len(events) >= limit:
            retry = max(1, int(window - (now - events[0])))
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests. Retry later."},
                headers={"Retry-After": str(retry)},
            )
        events.append(now)
        return await call_next(request)
