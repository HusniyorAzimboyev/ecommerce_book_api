"""HTTP Range support, so the online reader can fetch only the pages it shows."""
import re

from django.http import FileResponse, HttpResponse, StreamingHttpResponse

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_BLOCK = 64 * 1024


def parse_range(header, size):
    """(start, end) inclusive for a single byte range, None to send the whole file,
    or False when the range cannot be satisfied."""
    match = _RANGE.match((header or "").strip())
    if not match or match.group(1) == match.group(2) == "":
        return None  # missing, malformed or multi-range: ignoring it is allowed
    first, last = match.groups()
    if first == "":
        length = int(last)
        return (max(0, size - length), size - 1) if length and size else False
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if last and int(last) < start:
        return None
    return (start, end) if start < size else False


def _slice(handle, start, length):
    try:
        handle.seek(start)
        while length > 0:
            block = handle.read(min(_BLOCK, length))
            if not block:
                break
            length -= len(block)
            yield block
    finally:
        handle.close()


def ranged_file_response(request, field_file, content_type):
    handle = field_file.open("rb")
    size = field_file.size
    wanted = parse_range(request.META.get("HTTP_RANGE"), size)
    if wanted is None:
        response = FileResponse(handle, content_type=content_type)
    elif wanted is False:
        handle.close()
        response = HttpResponse(status=416)
        response["Content-Range"] = f"bytes */{size}"
    else:
        start, end = wanted
        length = end - start + 1
        response = StreamingHttpResponse(_slice(handle, start, length), status=206, content_type=content_type)
        response["Content-Length"] = str(length)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Accept-Ranges"] = "bytes"
    return response
