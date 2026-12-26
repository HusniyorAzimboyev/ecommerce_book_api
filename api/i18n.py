"""Pick the response language: catalog names (genre names for now) and error messages."""
from django.utils import translation

SUPPORTED = ("en", "uz", "ru")
DEFAULT = "en"


def request_language(request):
    """`?lang=` wins; otherwise the best match in `Accept-Language`; otherwise English."""
    if request is None:
        return DEFAULT
    # DRF requests wrap the Django one; both expose GET and headers.
    lang = (request.GET.get("lang") or "").strip().lower()[:2]
    if lang in SUPPORTED:
        return lang

    header = request.headers.get("Accept-Language", "")
    candidates = []
    for position, part in enumerate(header.split(",")):
        piece = part.strip()
        if not piece:
            continue
        code, _, params = piece.partition(";")
        quality = 1.0
        if params.strip().startswith("q="):
            try:
                quality = float(params.strip()[2:])
            except ValueError:
                quality = 0.0
        candidates.append((-quality, position, code.strip().lower()[:2]))
    for _, _, code in sorted(candidates):
        if code in SUPPORTED:
            return code
    return DEFAULT


class ApiMessagesMiddleware:
    """Answers API errors in Russian when the site is in Russian (translations are in locale/).

    Only for /api/, so the admin stays as it was. Other languages keep the English messages.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/api/") and request_language(request) == "ru":
            with translation.override("ru"):
                return self.get_response(request)
        return self.get_response(request)
