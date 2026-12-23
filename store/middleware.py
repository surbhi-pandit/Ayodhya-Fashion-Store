import time
from collections import defaultdict, deque

from django.conf import settings
from django.http import JsonResponse


class SimpleRateLimitMiddleware:
    """Sliding-window rate limiter protecting auth, checkout, and API endpoints."""

    PROTECTED_PREFIXES = (
        '/account/login/',
        '/account/register/',
        '/account/password-reset/',
        '/api/',
    )

    def __init__(self, get_response):
        self.get_response = get_response
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def __call__(self, request):
        if getattr(settings, 'ENABLE_RATE_LIMITING', True):
            path = request.path
            if any(path.startswith(p) for p in self.PROTECTED_PREFIXES):
                limit = 40 if path.startswith('/api/') else 20
                window = 60.0
                ip = request.META.get('REMOTE_ADDR', 'local')
                key = f"{ip}:{path.split('/')[1]}"
                now = time.monotonic()
                bucket = self._hits[key]
                while bucket and (now - bucket[0]) > window:
                    bucket.popleft()
                if len(bucket) >= limit:
                    return JsonResponse(
                        {'ok': False, 'error': 'Too many requests. Please wait a minute and retry.'},
                        status=429,
                    )
                bucket.append(now)
        return self.get_response(request)
