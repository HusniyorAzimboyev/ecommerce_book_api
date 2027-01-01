import logging

from django.core.cache import caches
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle

log = logging.getLogger(__name__)


class AnonReaderThrottle(AnonRateThrottle):
    """Limits signed-out visitors on the open reading endpoints (the book's text and its PDF stream).

    The rate is DEFAULT_THROTTLE_RATES["anon_read"]. Signed-in readers are not counted:
    AnonRateThrottle only keys on requests without a user.
    """

    scope = "anon_read"


class AiThrottle(SimpleRateThrottle):
    """Limits AI book picks per account, or per address for signed-out visitors."""

    def get_cache_key(self, request, view):
        user = request.user
        ident = f"user-{user.pk}" if user and user.is_authenticated else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}

    def allow_request(self, request, view):
        try:
            self.cache = caches["ai_limits"]
            return super().allow_request(request, view)
        except Exception as exc:  # Redis down: keep limiting in this worker rather than fail or stop limiting.
            log.warning("AI limit cache unavailable (%s); counting in this worker", type(exc).__name__)
            self.cache = caches["default"]
            return super().allow_request(request, view)


class AiMinuteThrottle(AiThrottle):
    scope = "ai_minute"


class AiDayThrottle(AiThrottle):
    scope = "ai_day"
