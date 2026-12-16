"""Pick the response language for catalog names (genre names for now)."""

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
