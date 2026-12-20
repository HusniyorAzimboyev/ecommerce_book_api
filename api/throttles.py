from rest_framework.throttling import AnonRateThrottle


class AnonReaderThrottle(AnonRateThrottle):
    """Limits signed-out visitors on the open reading endpoints (the book's text and its PDF stream).

    The rate is DEFAULT_THROTTLE_RATES["anon_read"]. Signed-in readers are not counted:
    AnonRateThrottle only keys on requests without a user.
    """

    scope = "anon_read"
