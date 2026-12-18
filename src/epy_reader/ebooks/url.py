import time
from pathlib import PurePosixPath
from typing import Tuple
from urllib.error import HTTPError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from epy_reader import __version__
from epy_reader.ebooks import Ebook
from epy_reader.models import BookMetadata

REQUEST_TIMEOUT = 15
MAX_REDIRECTS = 5
MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024


def _validated_target(url: str) -> Tuple[str, int, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only HTTP and HTTPS URLs with a hostname are supported.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing user credentials are not supported.")

    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as e:
        raise ValueError("URL contains an invalid port.") from e

    request_target = parsed.path or "/"
    if parsed.query:
        request_target += "?" + parsed.query
    return parsed.scheme, port, request_target


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, new_url):
        return None


def _fetch_once(url: str, max_bytes: int) -> Tuple[int, str, bytes]:
    parsed = urlparse(url)
    _validated_target(url)
    opener = build_opener(ProxyHandler(), _NoRedirectHandler())
    request = Request(
        url,
        headers={
            "User-Agent": f"epy/v{__version__}",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.8",
        },
    )
    try:
        response = opener.open(request, timeout=REQUEST_TIMEOUT)
    except HTTPError as error:
        status = error.code
        location = error.headers.get("Location", "")
        error.close()
        return status, location, b""

    with response:
        status = response.getcode()
        location = response.headers.get("Location", "")
        if status in {301, 302, 303, 307, 308}:
            return status, location, b""

        content_length = response.headers.get("Content-Length")
        if content_length is not None and int(content_length) > max_bytes:
            raise ValueError("URL response exceeds the configured size limit.")

        deadline = time.monotonic() + REQUEST_TIMEOUT
        raw_response = getattr(getattr(response, "fp", None), "raw", None)
        response_socket = getattr(raw_response, "_sock", None)
        chunks = []
        size = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("URL response exceeded the time limit.")
            if response_socket is not None:
                response_socket.settimeout(remaining)
            chunk = response.read(min(READ_CHUNK_BYTES, max_bytes + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("URL response exceeds the configured size limit.")
        return status, location, b"".join(chunks)


def _fetch(url: str, max_bytes: int) -> bytes:
    current_url = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        status, location, content = _fetch_once(current_url, max_bytes)
        if status in {301, 302, 303, 307, 308}:
            if not location:
                raise OSError(f"URL returned redirect status {status} without a destination.")
            if redirect_count == MAX_REDIRECTS:
                raise OSError("URL exceeded the maximum number of redirects.")
            current_url = urljoin(current_url, location)
            continue
        if not 200 <= status < 300:
            raise OSError(f"URL returned HTTP status {status}.")
        return content
    raise OSError("URL exceeded the maximum number of redirects.")


class URL(Ebook):
    def __init__(self, url: str):
        self.path = url
        self.file = url
        self.contents = ("_",)
        self.toc_entries = tuple()

    def get_meta(self) -> BookMetadata:
        return BookMetadata()

    def initialize(self) -> None:
        self.html = _fetch(self.path, MAX_HTML_BYTES).decode()

    def get_raw_text(self, _) -> str:
        return self.html

    def get_img_bytestr(self, src: str) -> Tuple[str, bytes]:
        image_url = urljoin(self.path, src)
        byte_str = _fetch(image_url, MAX_IMAGE_BYTES)
        return PurePosixPath(urlparse(src).path).name, byte_str

    def cleanup(self) -> None:
        return
